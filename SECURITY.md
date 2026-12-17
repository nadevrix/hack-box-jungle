# Security

## What this project does, and does not do

Hack Box Jungle helps people check their own projects. The outside tests only ever run against our own copy of the project, inside a container with no network. There is no option to point them at a website.

The repository holds no malware and no exploits. The security tools are known open source projects, and `docker/build.sh` downloads them from their authors.

`examples/leaky-shop` is broken on purpose, to test the tools. Never deploy it.

## Private projects on the public page

- The GitHub App can read the contents of the projects that the person chose, and nothing else. It cannot write.
- The code goes from GitHub to our computer, is checked in a closed container, and is deleted when the check ends. It does not pass through Cloudflare.
- GitHub tokens are stored encrypted (AES-GCM). Of the keys for AI agents we store only a hash.
- The models on Cortensor get the warnings, with file names and lines. They do not get the code.
- Reports are deleted after 30 days. "Delete everything" removes the account, the key and the private reports at once.

## Report a problem

If you find a hole in this project, please use [a private report](https://github.com/nadevrix/hack-box-jungle/security/advisories/new). For any other question, open an issue.
