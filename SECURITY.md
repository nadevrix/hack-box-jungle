# Security

## What this project does, and does not do

Hack Box Jungle helps people check their own projects. The outside tests only ever run against our own copy of the project, inside a container with no network. There is no option to point them at a website.

The repository holds no malware and no exploits. The security tools are known open source projects, and `docker/build.sh` downloads them from their authors.

`examples/leaky-shop` is broken on purpose, to test the tools. Never deploy it.

## Starting a stranger's project

- The install container reaches the package stores through a proxy with a fixed list, and runs no code of the project.
- The run container has no network, no privileges, and limits for memory, CPU and processes.
- A Python project runs on a read-only disk, with 160 MB in memory to write in.
- A JavaScript project has to build, so it writes in a Docker volume. Docker cannot cap the size of a volume without root, so we look instead: every two seconds at the free space of the disk, and every fifteen at what the project wrote, counted from a container of ours. At 3 GB, or when less than 3 GB of the disk is free, the project is stopped. A count that fails stops it too. This is a watch and not a wall: a project can write for some seconds before we see it.
- Containers share the kernel of the machine. A virtual machine for each project would be safer, and it is on the list. Until then, run this on a computer that holds nothing valuable.

## What the audited project can and cannot do

- Its ignore files, `# nosec` and `gitleaks:allow` do not count: we remove or override them in our copy.
- ShellCheck (`# shellcheck disable=`) and Trivy (`#trivy:ignore`) obey comments inside a file, and they have no option to turn that off. A project can hide a warning of those two tools from itself that way.
- Its text reaches the model only as the words of a warning, never as instructions, and plain code checks what the model answers.

## Private projects on the public page

- The GitHub App can read the contents of the projects that the person chose, and nothing else. It cannot write.
- The code goes from GitHub to our computer, is checked in a closed container, and is deleted when the check ends. It does not pass through Cloudflare.
- GitHub tokens are stored encrypted (AES-GCM). Of the keys for AI agents we store only a hash.
- The models on Cortensor get the warnings, with file names and lines. They do not get the code.
- Reports are deleted after 30 days. "Delete everything" removes the account, the key and the private reports at once.

## Report a problem

If you find a hole in this project, please use [a private report](https://github.com/nadevrix/hack-box-jungle/security/advisories/new). For any other question, open an issue.
