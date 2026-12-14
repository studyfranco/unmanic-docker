use anyhow::{Context, Result, ensure};
use fast_ssim2::{PixelFormat, PixelView};
use serde::Deserialize;
use std::io::{BufRead, BufReader, Read};
use std::path::Path;
use std::process::{Child, ChildStdout, Command, Stdio};

#[derive(Deserialize)]
struct Probe {
    streams: Vec<Video>,
}

#[derive(Deserialize)]
pub struct Video {
    pub width: u32,
    pub height: u32,
    pix_fmt: String,
    color_space: Option<String>,
    color_transfer: Option<String>,
    color_primaries: Option<String>,
}

fn tag<'a>(value: &'a Option<String>, default: &'a str) -> &'a str {
    value
        .as_deref()
        .filter(|v| !matches!(*v, "unknown" | "unspecified" | "reserved"))
        .unwrap_or(default)
}

impl Video {
    pub fn len(&self) -> Result<usize> {
        (self.width as usize)
            .checked_mul(self.height as usize)
            .and_then(|n| n.checked_mul(6))
            .context("invalid frame dimensions")
    }
    fn hdr(&self) -> bool {
        matches!(
            self.color_transfer.as_deref(),
            Some("smpte2084" | "arib-std-b67")
        )
    }
    fn filter(&self) -> String {
        let rgb = ["rgb", "bgr", "gbr", "rgba", "bgra", "argb", "abgr"]
            .iter()
            .any(|p| self.pix_fmt.starts_with(p));
        let matrix = tag(
            &self.color_space,
            if rgb {
                "gbr"
            } else if self.hdr() {
                "bt2020nc"
            } else if self.height <= 576 {
                "smpte170m"
            } else {
                "bt709"
            },
        );
        let prim = tag(
            &self.color_primaries,
            if self.hdr() { "bt2020" } else { "bt709" },
        );
        let trc = tag(
            &self.color_transfer,
            if rgb { "iec61966-2-1" } else { "bt709" },
        );
        let out_trc = if self.hdr() { trc } else { "iec61966-2-1" };
        let out_prim = if self.hdr() { "bt2020" } else { "bt709" };
        format!(
            "zscale=matrixin={matrix}:transferin={trc}:primariesin={prim}:matrix=gbr:transfer={out_trc}:primaries={out_prim}:range=full,format=gbrp16le,format=rgb48le"
        )
    }
    pub fn view<'a>(&self, buf: &'a [u8]) -> Result<PixelView<'a>> {
        let format = match self.color_transfer.as_deref() {
            Some("smpte2084") => PixelFormat::RGB16_BT2100_PQ,
            Some("arib-std-b67") => PixelFormat::RGB16_BT2100_HLG_1000,
            _ => PixelFormat::RGB16_SRGB,
        };
        PixelView::new(
            buf,
            self.width,
            self.height,
            self.width as usize * 6,
            format,
        )
        .map_err(|e| anyhow::anyhow!("{e}"))
    }
}

pub struct Decoder {
    pub video: Video,
    child: Child,
    stdout: BufReader<ChildStdout>,
}

impl Decoder {
    pub fn open(path: &Path) -> Result<Self> {
        let probe = Command::new("ffprobe")
            .args([
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,pix_fmt,color_space,color_transfer,color_primaries",
                "-of",
                "json",
                "-i",
            ])
            .arg(path)
            .output()
            .context("starting ffprobe")?;
        ensure!(
            probe.status.success(),
            "ffprobe {}: {}",
            path.display(),
            String::from_utf8_lossy(&probe.stderr)
        );
        let video = serde_json::from_slice::<Probe>(&probe.stdout)?
            .streams
            .into_iter()
            .next()
            .context("no video stream")?;
        ensure!(video.width > 0 && video.height > 0, "empty frame");
        let mut child = Command::new("ffmpeg")
            .args([
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-noautorotate",
                "-i",
            ])
            .arg(path)
            .args([
                "-map",
                "0:v:0",
                "-filter_threads",
                "1",
                "-vf",
                &video.filter(),
                "-fps_mode",
                "passthrough",
                "-threads",
                "1",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb48le",
                "pipe:1",
            ])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .spawn()
            .context("starting ffmpeg")?;
        let stdout = BufReader::new(child.stdout.take().expect("piped stdout"));
        Ok(Self {
            video,
            child,
            stdout,
        })
    }
    pub fn next(&mut self, buf: &mut Vec<u8>) -> Result<bool> {
        if self.stdout.fill_buf()?.is_empty() {
            ensure!(self.child.wait()?.success(), "ffmpeg decoder failed");
            return Ok(false);
        }
        buf.resize(self.video.len()?, 0);
        self.stdout
            .read_exact(buf)
            .context("incomplete rawvideo frame")?;
        #[cfg(target_endian = "big")]
        for pair in buf.chunks_exact_mut(2) {
            pair.swap(0, 1);
        }
        Ok(true)
    }
    pub fn compatible(&self, other: &Self) -> Result<()> {
        ensure!(
            (self.video.width, self.video.height) == (other.video.width, other.video.height),
            "frame dimensions differ"
        );
        Ok(())
    }
}
impl Drop for Decoder {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
