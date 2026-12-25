# 10. Plain pages for the website

December 2026. Accepted.

## The problem

The website has seven pages. They rarely change, except for the results of the benchmark, which grow every night.

## Options

1. Next.js. A server could put the results into the page, but it brings React, a build and a long list of packages to keep updated.
2. A static site generator. It needs only one template for all pages, and it is one more tool.
3. HTML, CSS and a little JavaScript, written by hand.

## Decision

Option 3. The folder `site` is the website, and there is nothing to build.

The results page asks GitHub for the file that the nightly workflow wrote. Nobody types the numbers in, so I can't make them look better than they are.

Vercel hosts the pages, because GitHub Pages can't send security headers. `vercel.json` tells browsers to load everything from the website itself, and only the results from GitHub. Scripts and styles inside a page don't run at all.

## What it costs

- The top and the bottom of the page are written down seven times. A test checks that they are all the same.
- The results need JavaScript, and GitHub has to answer. If one of them is missing, the page says so and links to the file.
- Other parts are copies too: the example, the workflow file and the list of pull requests. Tests compare them with the README and the benchmark.
- The address of the website is in every page. If I get a domain, I have to replace it everywhere.
