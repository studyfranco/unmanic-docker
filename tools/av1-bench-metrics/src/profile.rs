use crate::decoder::Decoder;
use anyhow::{Result, ensure};
use serde_json::{Value, json};
use std::path::Path;

#[derive(Default)]
struct Texture {
    blocks: u64,
    flat: u64,
    interior: u64,
    energy: f64,
}

impl Texture {
    fn accumulate(&mut self, pixels: &[u8], width: usize, height: usize) {
        for y in (0..height).step_by(8) {
            for x in (0..width).step_by(8) {
                let w = 8.min(width - x);
                let h = 8.min(height - y);
                let mut luma = [[0.; 8]; 8];
                let mut sum = 0.;
                let mut squares = 0.;
                for (j, row) in luma.iter_mut().enumerate().take(h) {
                    for (i, pixel) in row.iter_mut().enumerate().take(w) {
                        let p = ((y + j) * width + x + i) * 6;
                        let channel = |k| {
                            f64::from(u16::from_ne_bytes([pixels[p + k], pixels[p + k + 1]]))
                                / 65535.
                        };
                        *pixel =
                            0.2126 * channel(0usize) + 0.7152 * channel(2) + 0.0722 * channel(4);
                        sum += *pixel;
                        squares += *pixel * *pixel;
                    }
                }
                let n = (w * h) as f64;
                self.blocks += 1;
                if squares / n - (sum / n).powi(2) <= 0.035f64.powi(2) {
                    self.flat += 1;
                    for j in 1..h - 1 {
                        for i in 1..w - 1 {
                            let lap = 4. * luma[j][i]
                                - luma[j - 1][i]
                                - luma[j + 1][i]
                                - luma[j][i - 1]
                                - luma[j][i + 1];
                            self.energy += lap * lap;
                            self.interior += 1;
                        }
                    }
                }
            }
        }
    }
}
pub fn run(input: &Path, step: usize) -> Result<Value> {
    let mut dec = Decoder::open(input)?;
    let mut stats = Texture::default();
    let mut buf = Vec::new();
    let mut frames = 0usize;
    let mut sampled = 0;
    while dec.next(&mut buf)? {
        if frames.is_multiple_of(step) {
            stats.accumulate(&buf, dec.video.width as usize, dec.video.height as usize);
            sampled += 1;
        }
        frames += 1;
    }
    ensure!(frames > 0, "empty video");
    Ok(
        json!({"hf_noise_energy": stats.energy/stats.interior.max(1) as f64,
        "flat_block_ratio": stats.flat as f64/stats.blocks as f64,"frames":frames,"sampled_frames":sampled}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn constant_partial_blocks_are_flat() {
        let mut stats = Texture::default();
        stats.accumulate(&[42; 9 * 9 * 6], 9, 9);
        assert_eq!(stats.flat, 4);
        assert_eq!(stats.interior, 36);
        assert!(stats.energy < 1e-20);
    }
}
