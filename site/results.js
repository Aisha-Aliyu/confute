// Fills in the results of the benchmark, which a workflow measures every night. They
// quote a model and other people's code, so they only enter the page as text.

const ADDRESS =
  "https://raw.githubusercontent.com/Aisha-Aliyu/confute/benchmark-results/results.json";

// cases: [{ pull, bug }], where bug says whether the pull request broke something
// results: the list that benchmark/measure.py writes
export function summarize(cases, results) {
  const answers = new Map();
  let bugs = 0;
  let found = 0;
  let others = 0;
  for (const { pull, bug } of cases) {
    const result = results.find((each) => each.pull === pull);
    if (!result) continue;
    const right = result.proven.some((each) => each.repaired);
    let answer = bug ? "No" : "Stayed silent";
    if (result.proven.length > 0) answer = right ? "Yes" : "Needs a look";
    let time = `${result.minutes} ${result.minutes === 1 ? "minute" : "minutes"}`;
    if (result.stopped) time += ", stopped early";
    answers.set(pull, { answer, time });
    bugs += bug ? 1 : 0;
    found += right ? 1 : 0;
    others += result.proven.filter((each) => !each.repaired).length;
  }

  if (answers.size < cases.length) {
    let text = "reviewed so far.";
    if (bugs === 1) text += ` It ${found ? "found" : "hasn't proven"} the one bug in them.`;
    if (bugs > 1) text += ` It found ${found} of the ${bugs} bugs in them.`;
    text += " A free model does a few every night, so this page fills up by itself.";
    return { answers, count: `${answers.size} of ${cases.length}`, text };
  }
  let text = "bugs found by a free model. It reported nothing else.";
  if (others > 0) {
    const things = others === 1 ? "1 more thing" : `${others} more things`;
    text = `bugs found by a free model. It also reported ${things}, which I check by hand.`;
  }
  return { answers, count: `${found} of ${bugs}`, text };
}

async function load(model) {
  const response = await fetch(ADDRESS, {
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error(`GitHub answered with ${response.status}`);
  const results = await response.json();
  return results.filter((each) => each.model === model);
}

function span(text, style) {
  const element = document.createElement("span");
  element.textContent = text;
  element.className = style;
  return element;
}

async function show() {
  const table = document.querySelector("table");
  const rows = [...table.tBodies[0].rows];
  const cases = rows.map((row) => ({ pull: row.dataset.pull, bug: "bug" in row.dataset }));
  let missing = "Not reviewed yet";
  let summary;
  try {
    summary = summarize(cases, await load(table.dataset.model));
  } catch {
    missing = "Not loaded";
    summary = {
      answers: new Map(),
      count: missing,
      text: "Your browser couldn't get the results from GitHub. Please try again later.",
    };
  }

  document.querySelector(".count").textContent = summary.count;
  document.querySelector(".sum").textContent = summary.text;
  for (const row of rows) {
    const { answer, time } = summary.answers.get(row.dataset.pull) ?? { answer: missing, time: "" };
    const style = { Yes: "proven", [missing]: "quiet" }[answer] ?? "";
    const cell = row.cells[1].firstElementChild;
    cell.replaceChildren(span(answer, style), span(time, "quiet"));
  }
}

if (globalThis.document) show();
