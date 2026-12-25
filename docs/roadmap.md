# Roadmap

Each step ends with something you can run.

- [x] Read a pull request. `confute show` prints the title, branches and changed files of any pull request you can access. Tests, types, lint and security checks run on every change.
- [x] Map the change. `confute map` compares the code before and after, names the functions that are new, changed or gone, and lists the places that use them.
- [x] Prove or drop. `confute prove` runs a pytest file against the code before and after the change, in a container with no network, and gives a verdict.
- [x] Investigate. The agent reads the change, makes a claim, writes the test and gets its verdict. First complete review in the terminal.
- [ ] Comment. Post proven findings on the right lines, once, from a GitHub Action.
- [ ] Measure. A benchmark of real pull requests, some of which broke something. Publish how many of these bugs Confute finds, what it reports besides them, and how long it takes.
- [x] Show it. [A website](https://confute.vercel.app) with a real review to read, and the results of the benchmark as they come in.
- [ ] Launch. Security review, fixes, and version 1.0.0 on the GitHub Marketplace and PyPI.
