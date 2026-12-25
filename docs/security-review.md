# Security review

December 2026, before version 1.0.0. The question was: if someone wanted to misuse Confute, or get at something they shouldn't, what is the easiest way?

They open a pull request. Confute reads whatever is in it and runs part of it. So the whole code was read with that person in mind, and every attack that looked possible was tried.

## What there is to protect

- The key for the model. Whoever has it spends your money.
- GitHub's token. It can read the repository and write on its pull requests.
- The machine Confute runs on, which may be your own.
- Your trust in what Confute reports.

## Who might attack

| Who | How | What stops them |
| --- | --- | --- |
| A stranger with a pull request from a fork | Changes the workflow so that it prints the secrets | GitHub gives these runs no secrets, and Confute skips them |
| The author of a pull request that you do review | Puts code in it that looks for keys and files | It only runs in a container. There is no network, no key and no file it could change, and after 60 seconds it is stopped |
| The same author | Writes orders to the agent into the title or the code | The agent can read the repository and ask for a test. It can't do anything else |
| The maker of a package that the project depends on | Runs a script while the package is installed | Only wheels are accepted. Unpacking one runs nothing |
| Someone who takes over a package that Confute itself needs | Publishes a bad version | Exact versions with checksums, none of them younger than a week, and a check for known vulnerabilities on every change and every Monday |

## OWASP Top 10 for Agentic Applications

This is [the list for 2026](https://genai.owasp.org/top-10-for-agentic-applications-2026/). The last column names the tests that would fail if a defense broke.

| Risk | In Confute | Proof |
| --- | --- | --- |
| ASI01 Agent Goal Hijack | Text from the pull request is marked as data. That is a request to the model, so nothing depends on it. To say anything, the agent still needs a test that fails on the new code | `test_the_author_cannot_close_a_tag`, `test_words_alone_report_nothing` |
| ASI02 Tool Misuse and Exploitation | Three small tools, and none of those that come with the SDK. Each path is resolved before it is opened, and each answer has a maximum length | `test_the_model_gets_our_three_tools_and_no_others`, `test_only_reads_files_of_the_repository` |
| ASI03 Identity and Privilege Abuse | The agent never gets GitHub's token. Docker and git never get the key for the model. Each job in the workflows has only the rights it needs | `test_the_agent_does_not_have_the_github_token`, `test_docker_never_sees_a_token_or_a_key`, `test_only_the_download_gets_the_token` |
| ASI04 Agentic Supply Chain Vulnerabilities | `uv.lock` holds the checksum of every package. The image for the container is pinned by checksum as well, and so is every action in the workflows that isn't Confute itself | The Security workflow |
| ASI05 Unexpected Code Execution | Code from the pull request runs in the container and nowhere else, and never while the network is on | `test_is_locked_down`, `test_refuses_a_package_that_runs_code_to_install_itself` |
| ASI06 Memory & Context Poisoning | The only memory is Confute's own comments. It ignores what others write | `test_does_not_believe_what_others_write` |
| ASI07 Insecure Inter-Agent Communication | There is one agent, and nobody it could talk to | |
| ASI08 Cascading Failures | The agent stops after 20 minutes, 40 steps or the budget, and the report then says that it is partial | `test_does_not_work_forever`, `test_stops_when_the_budget_is_used_up`, `test_admits_that_a_review_ended_early` |
| ASI09 Human-Agent Trust Exploitation | A comment carries the whole test and quotes the line it relies on, so you can check it without Confute | `test_a_comment_has_everything_needed_to_check_it` |
| ASI10 Rogue Agents | Each review starts a new agent in an empty folder, without the settings of the machine, and ends it afterwards | `test_settings_on_the_machine_stay_out` |

## What it found

All of these are repaired.

1. A pull request could run code while the network was on. uv has a switch, `--no-build`, that refuses every package with a script to run. But a line with `--no-binary` in `requirements.txt` makes an exception from it, and so did a line break inside a dependency in `pyproject.toml`. No key was in reach at that moment, but it broke a promise. Now [dependencies.py](../src/confute/dependencies.py) takes the list apart first. Packages and the addresses of indexes go through, options about how to install are left out, and anything else stops the review.
2. A pull request could get the key, if the workflow checked it out before it started Confute, on a machine with an old pipx. Version 1.4.3, the one in Ubuntu 24.04, loads a file called `pip.py` from the folder it starts in. GitHub's own machines have a newer version, which doesn't. The action now changes to its own folder first.
3. The benchmark runs the code of other projects, and that job had a token that could write to this repository. Now it can only read, and a second job stores the results.
4. Docker and git had the key for the model in their environment, though neither needs it.
5. The image for the container could have changed under the same name. It is pinned by checksum now, and the packages that come with pytest have to be at least a week old, like all the others.
6. A package that Confute had not installed could pass for a bug. The new code failed with "No module named", just as predicted, and that counted as proven. Now the same test must be able to import that module from the old code, or the claim is dropped.

## Still open

- The container shares the kernel with the machine, so a bug in the kernel could let code out. GitHub throws its machines away after each job. On your own, a virtual machine is the stronger wall.
- Code can fake the result of its own test, and a clever text can talk the agent out of a claim. Confute then says nothing. So don't take its silence for an approval, least of all with an author you don't trust.
- Whoever tricks the agent can also get a sentence of their own into a comment on their own pull request. It appears as plain text, without links, pictures or mentions.
- A list of dependencies can name any address, and uv will ask there. In a company network, that is a way to knock on the doors of other machines. The answer never reaches the pull request's author, apart from the reason why a package could not be installed.
- Whoever can push branches to a repository can change its workflows and read its secrets. That holds for every secret on GitHub, and Confute can't prevent it.
- Nobody from outside has checked all this yet. If you find something, [SECURITY.md](../SECURITY.md) says how to report it.
