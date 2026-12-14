use crate::decoder::Decoder;
use anyhow::{Context, Result, ensure};
use fast_ssim2::{Ssimulacra2Reference, compute_ssimulacra2, compute_ssimulacra2_maps};
use rayon::prelude::*;
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::path::Path;

#[derive(Clone, Copy, Serialize)]
struct Score {
    frame: usize,
    score: f64,
}

fn summary(mut scores: Vec<Score>, frames: usize) -> Result<Value> {
    ensure!(!scores.is_empty(), "no sampled frames");
    ensure!(
        scores.iter().all(|s| s.score.is_finite()),
        "non-finite SSIMULACRA2"
    );
    scores.sort_by(|a, b| a.score.total_cmp(&b.score).then(a.frame.cmp(&b.frame)));
    let percentile = |p: f64| {
        let rank = p * (scores.len() - 1) as f64;
        let lo = scores[rank.floor() as usize].score;
        lo + rank.fract() * (scores[rank.ceil() as usize].score - lo)
    };
    Ok(
        json!({"frames":frames,"sampled_frames":scores.len(),"mean":scores.iter().map(|s|s.score).sum::<f64>()/scores.len() as f64,"p05":percentile(0.05),"p01":percentile(0.01),"min":scores[0].score,"worst_frames": &scores[..scores.len().min(5)]}),
    )
}

#[derive(Clone, Copy)]
pub struct Crop {
    w: usize,
    h: usize,
}
impl std::str::FromStr for Crop {
    type Err = anyhow::Error;
    fn from_str(s: &str) -> Result<Self> {
        let (w, h) = s.split_once('x').context("use WIDTHxHEIGHT")?;
        let (w, h) = (w.parse()?, h.parse()?);
        ensure!(w > 0 && h > 0, "crop dimensions must be positive");
        Ok(Self { w, h })
    }
}
fn maximal_crop(map: &[f32], width: usize, height: usize, crop: Crop, frame: usize) -> Value {
    let stride = width + 1;
    let mut integral = vec![0.; stride * (height + 1)];
    for y in 0..height {
        let mut row = 0.;
        for x in 0..width {
            row += f64::from(map[y * width + x]);
            integral[(y + 1) * stride + x + 1] = row + integral[y * stride + x + 1];
        }
    }
    let (w, h) = (crop.w.min(width), crop.h.min(height));
    let mut peak = f64::NEG_INFINITY;
    let mut best = (0, 0);
    for y in 0..=height - h {
        for x in 0..=width - w {
            let sum = integral[(y + h) * stride + x + w]
                - integral[y * stride + x + w]
                - integral[(y + h) * stride + x]
                + integral[y * stride + x];
            if sum > peak {
                peak = sum;
                best = (x, y);
            }
        }
    }
    json!({"frame":frame,"x":best.0,"y":best.1,"width":w,"height":h})
}
#[derive(Default)]
struct Pair {
    frame: usize,
    reference: Vec<u8>,
    dist: Vec<u8>,
}

pub fn compare(
    reference: &Path,
    dist: &Path,
    step: usize,
    threads: usize,
    crop: Option<Crop>,
) -> Result<Value> {
    let mut source = Decoder::open(reference)?;
    let mut enc = Decoder::open(dist)?;
    source.compatible(&enc)?;
    let mut slots: Vec<_> = (0..threads).map(|_| Pair::default()).collect();
    let mut scores = Vec::new();
    let mut frame = 0usize;
    let mut worst: Option<(f64, Pair)> = None;
    let mut skip = Vec::new();
    let mut eof = false;
    while !eof {
        let mut used = 0;
        while used < slots.len() {
            let selected = frame.is_multiple_of(step);
            let slot = &mut slots[used];
            let has_ref = source.next(if selected {
                &mut slot.reference
            } else {
                &mut skip
            })?;
            let has_dist = enc.next(if selected { &mut slot.dist } else { &mut skip })?;
            ensure!(has_ref == has_dist, "frame count mismatch at {frame}");
            if !has_ref {
                eof = true;
                break;
            }
            if selected {
                slot.frame = frame;
                used += 1;
            }
            frame += 1;
        }
        let batch: Vec<f64> = slots[..used]
            .par_iter()
            .map(|p| -> Result<f64> {
                Ok(compute_ssimulacra2(
                    &source.video.view(&p.reference)?,
                    &enc.video.view(&p.dist)?,
                )?)
            })
            .collect::<Result<_>>()?;
        for (pair, score) in slots.iter_mut().zip(batch) {
            scores.push(Score {
                frame: pair.frame,
                score,
            });
            if crop.is_some() && worst.as_ref().is_none_or(|(s, _)| score < *s) {
                let (s, saved) = worst.get_or_insert_with(Default::default);
                *s = score;
                std::mem::swap(saved, pair);
            }
        }
    }
    let mut result = summary(scores, frame)?;
    if let (Some(crop), Some((_, pair))) = (crop, worst) {
        let maps = compute_ssimulacra2_maps(
            &source.video.view(&pair.reference)?,
            &enc.video.view(&pair.dist)?,
        )?;
        result["worst_crop"] =
            maximal_crop(&maps.diffmap(), maps.width, maps.height, crop, pair.frame);
    }
    Ok(result)
}

struct Candidate {
    id: String,
    decoder: Decoder,
    buf: Vec<u8>,
    scores: Vec<Score>,
}
pub fn batch(reference: &Path, dists: &[String], step: usize) -> Result<Value> {
    let mut source = Decoder::open(reference)?;
    let mut candidates = Vec::<Candidate>::new();
    for spec in dists {
        let (id, path) = spec.split_once('=').context("--dist requires id=path")?;
        ensure!(
            !id.is_empty() && !path.is_empty() && !candidates.iter().any(|c| c.id == id),
            "empty path or empty/duplicate candidate ID: {spec}"
        );
        let decoder = Decoder::open(Path::new(path))?;
        source.compatible(&decoder)?;
        candidates.push(Candidate {
            id: id.to_owned(),
            decoder,
            buf: Vec::new(),
            scores: Vec::new(),
        });
    }
    let mut buf = Vec::new();
    let mut frame = 0usize;
    loop {
        let present = source.next(&mut buf)?;
        for c in &mut candidates {
            ensure!(
                present == c.decoder.next(&mut c.buf)?,
                "{}: frame count mismatch at {frame}",
                c.id
            );
        }
        if !present {
            break;
        }
        if frame.is_multiple_of(step) {
            let cached = Ssimulacra2Reference::new(&source.video.view(&buf)?)?;
            candidates.par_iter_mut().try_for_each(|c| -> Result<()> {
                let score = cached.compare(&c.decoder.video.view(&c.buf)?)?;
                c.scores.push(Score { frame, score });
                Ok(())
            })?;
        }
        frame += 1;
    }
    let results = candidates
        .into_iter()
        .map(|c| Ok((c.id, summary(c.scores, frame)?)))
        .collect::<Result<BTreeMap<_, _>>>()?;
    Ok(json!({"frames":frame,"results":results}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn spot() {
        let mut map = vec![0.; 5 * 4];
        for i in [8, 9, 13, 14] {
            map[i] = 2.;
        }
        assert_eq!(
            maximal_crop(&map, 5, 4, Crop { w: 2, h: 2 }, 4),
            json!({"x":3,"y":1,"width":2,"height":2,"frame":4})
        );
    }
    #[test]
    fn percentiles() {
        let scores = vec![
            Score {
                frame: 2,
                score: 100.,
            },
            Score {
                frame: 0,
                score: 0.,
            },
        ];
        let r = summary(scores, 3).unwrap();
        assert_eq!(r["p05"], 5.);
        assert_eq!(r["p01"], 1.);
        assert_eq!(r["worst_frames"][0]["frame"], 0);
    }
}
