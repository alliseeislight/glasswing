mod calculator;
mod clipboard;
mod config;
mod desktop;
mod fuzzy;
mod history;
mod ipc;
mod paths;
mod results;
mod search;
mod ui;
mod util;

use anyhow::Result;
use clap::{Parser, Subcommand};
use std::sync::Arc;

#[derive(Debug, Parser)]
#[command(name = "lucent", about = "A frosted-glass command palette for Wayland")]
struct Cli {
    #[command(subcommand)]
    command: Option<CliCommand>,
}

#[derive(Debug, Subcommand)]
enum CliCommand {
    /// Rewrite the default config file
    Init,
    /// Show the palette
    Show,
    /// Hide the palette
    Hide,
    /// Toggle the palette (default)
    Toggle,
    /// Quit the running Lucent instance
    Quit,
}

fn main() -> Result<()> {
    let cli = Cli::parse();
    let requested = cli.command.unwrap_or(CliCommand::Toggle);

    if matches!(requested, CliCommand::Init) {
        let path = config::Config::reset()?;
        println!("Wrote {}", path.display());
        return Ok(());
    }

    match ipc::listen()? {
        Some(commands) => {
            if matches!(requested, CliCommand::Quit) {
                return Ok(());
            }
            let config = config::Config::load()?;
            let clipboard = clipboard::ClipboardHistory::load();
            let engine = Arc::new(search::SearchEngine::new(&config, clipboard.clone()));
            let start_visible = !matches!(requested, CliCommand::Hide);
            ui::run(config, engine, clipboard, commands, start_visible)
        }
        None => {
            let command = match requested {
                CliCommand::Hide => ipc::Command::Hide,
                CliCommand::Quit => ipc::Command::Quit,
                _ => ipc::Command::Toggle,
            };
            ipc::send(command)
        }
    }
}
