mod decoder;
mod metric;
mod profile;
use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use std::{io::Write, num::NonZeroUsize, path::PathBuf};
#[derive(Parser)]
#[command(version = concat!(env!("CARGO_PKG_VERSION"), " (fast-ssim2 0.10.0)"))]
struct Cli {
    #[command(subcommand)]
    command: Action,
}
#[derive(Args)]
struct Run {
    #[arg(long = "ref")]
    reference: PathBuf,
    #[arg(long, default_value = "1")]
    step: NonZeroUsize,
    #[arg(long, default_value = "4")]
    threads: NonZeroUsize,
}
#[derive(Subcommand)]
enum Action {
    Compare {
        #[command(flatten)]
        run: Run,
        #[arg(long)]
        dist: PathBuf,
        #[arg(long)]
        worst_crop: Option<metric::Crop>,
    },
    Batch {
        #[command(flatten)]
        run: Run,
        #[arg(long, required = true)]
        dist: Vec<String>,
    },
    Profile {
        #[arg(long)]
        input: PathBuf,
        #[arg(long, default_value = "24")]
        step: NonZeroUsize,
    },
}
fn main() -> Result<()> {
    let action = Cli::parse().command;
    if let Action::Compare { run, .. } | Action::Batch { run, .. } = &action {
        rayon::ThreadPoolBuilder::new()
            .num_threads(run.threads.get())
            .build_global()?;
    }
    let report = match action {
        Action::Compare {
            run,
            dist,
            worst_crop,
        } => metric::compare(
            &run.reference,
            &dist,
            run.step.get(),
            run.threads.get(),
            worst_crop,
        )?,
        Action::Batch { run, dist } => metric::batch(&run.reference, &dist, run.step.get())?,
        Action::Profile { input, step } => profile::run(&input, step.get())?,
    };
    let mut out = std::io::stdout().lock();
    serde_json::to_writer(&mut out, &report)?;
    writeln!(out)?;
    Ok(())
}
