#![forbid(unsafe_code)]
//! Shared browser policy. No Windows APIs and no renderer handles.
pub mod navigation;
pub mod profile;
pub mod shell;
pub mod tabs;
