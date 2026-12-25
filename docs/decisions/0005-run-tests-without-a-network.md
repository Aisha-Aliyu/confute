# 5. Install with the network on, test with it off

December 2026. Accepted.

## The problem

To prove a bug, Confute has to run code that a stranger wrote. That code could read the tokens on the machine, call home or change files. It also needs the packages the project depends on, and those come over the network.

## Options

1. A virtual environment and an ordinary process. Fast, and nothing extra to install. The code under test could read whatever Confute can read.
2. A container that runs `pip install .` and then the test. Installing a project runs its build script, so code from the pull request would run while the network is on.
3. A container in two steps. The network is on while the dependencies are installed, and at that point the code isn't there yet. Then the code goes in and the network goes off.

## Decision

Option 3. The first step gets the list of dependencies and nothing else. The list comes from `pyproject.toml`, or from `requirements.txt` if there is none in there. Only wheels are accepted, because a wheel is unpacked and never run. The list can hold options too, and one of them, `--no-binary`, would let packages run their build scripts after all. So Confute takes the packages and the addresses of indexes from it, leaves out options about how to install, and stops at anything else.

In the second step the code is mounted read-only. The test runs as a user with no rights, without a network, with 1 GB of memory and 60 seconds. Every run gets a new container, so one test can't leave anything behind for the next. The time limit runs inside the container. It holds even if Confute itself is stopped halfway.

## What it costs

- A dependency that has no wheel stops the review, and so does a line like `-e .` or `--no-index`.
- The project itself is never installed, so code that only exists after a build is missing. Out of forty well-known projects, 33 could be imported in December 2026. Four of the others generate a version file when they are built.
- Tests run on Python 3.14, whatever version the project uses.
- pytest and the packages it needs are loaded before the test starts, so Confute can't review those.
- Docker keeps the image for the next review. It holds the dependencies and the list of them, and none of the project's code. `docker image prune --all --filter label=confute` removes it.
- A container shares the kernel with the machine around it, so a bug in the kernel could let code out. GitHub throws its runners away after each job. Anywhere else a virtual machine would be the stronger wall.
- The code runs in the same process as the test, so code that wants to cheat can fake its own result. Confute looks for mistakes. It is no defence against an author who hides something on purpose.
