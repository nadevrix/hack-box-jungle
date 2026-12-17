# Security

## What this project does, and does not do

Hack Box Jungle helps people check their own projects. The outside tests only ever run against our own copy of the project, inside a container with no network. There is no option to point them at a website.

The repository holds no malware and no exploits. The security tools are known open source projects, and `docker/build.sh` downloads them from their authors.

`examples/leaky-shop` is broken on purpose, to test the tools. Never deploy it.

## Report a problem

If you find a hole in this project, please use [a private report](https://github.com/nadevrix/hack-box-jungle/security/advisories/new). For any other question, open an issue.
