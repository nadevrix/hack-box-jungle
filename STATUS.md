# Project Status – Hack Box Jungle

**Maintainer:** @nadevrix
**Current Version:** v0.1.0
**Status:** Active, hackathon release

## Current State

- The web page, the waiting line and the terminal command work from end to end.
- Ten tools run by themselves: eight on code and files, two on the running app, plus our own probe.
- It starts Flask, FastAPI, Django, Next.js, Vite and simple Node projects in a closed container.
- One OpenMinion agent on Cortensor Portal joins the repeated warnings.

## Next Steps

- Log in with GitHub, to read private projects with read-only access
- Tools for Go, Rust and PHP
- A virtual machine for each project, instead of a container

## Known Issues

- The AI step depends on how busy Portal is. After 15 minutes the report comes out with its repeated lines.
- Projects that need a database, keys or the internet to start do not start here. The report says so.
- Containers share the kernel of the machine. Run it on a computer that holds nothing valuable.
