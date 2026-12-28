// Fills in the results of the benchmark, which a workflow measures every night. They
// quote a model and other people's code, so they only enter the page as text.

const ADDRESS =
  "https://raw.githubusercontent.com/Aisha-Aliyu/confute/benchmark-results/results.json";

const READ = { "new bug": "A new bug", "false alarm": "False alarm" };

// cases: [{ pull, bug, besides }], where bug says whether the pull request broke something,
// and besides what I think of anything else that was reported, once I have read it
// results: the list that benchmark/measure.py writes
export function summarize(cases, results) {
  const answers = new Map();
  let bugs = 0;
  let found = 0;
  const others = { "new bug": 0, "false alarm": 0, unread: 0 };
  for (const { pull, bug, besides } of cases) {
    const result = results.find((each) => each.pull === pull);
    if (!result) continue;
    const right = result.proven.some((each) => each.repaired);
    const rest = result.proven.filter((each) => !each.repaired).length;
    const read = rest === 1 ? besides : undefined; // I have read one report, and no other
    let answer = bug ? "No" : "Stayed silent";
    if (result.proven.length > 0) answer = right ? "Yes" : (READ[read] ?? "Needs a look");
    let time = `${result.minutes} ${result.minutes === 1 ? "minute" : "minutes"}`;
    if (result.stopped) time += ", stopped early";
    answers.set(pull, { answer, time });
    bugs += bug ? 1 : 0;
    found += right ? 1 : 0;
    others[read ?? "unread"] += rest;
  }
  const also = describe(others);

  if (answers.size < cases.length) {
    let text = "reviewed so far.";
    if (bugs === 1) text += ` It ${found ? "found" : "hasn't proven"} the one bug in them.`;
    if (bugs > 1) text += ` It found ${found} of the ${bugs} bugs in them.`;
    if (also) text += ` It also reported ${also}.`;
    text += " A free model does a few every night, so this page fills up by itself.";
    return { answers, count: `${answers.size} of ${cases.length}`, text };
  }
  const text = `bugs found by a free model. It ${also ? `also reported ${also}` : "reported nothing else"}.`;
  return { answers, count: `${found} of ${bugs}`, text };
}

function describe({ "new bug": fresh, "false alarm": wrong, unread }) {
  const parts = [];
  if (fresh) parts.push(fresh === 1 ? "a bug that nobody had noticed" : `${fresh} bugs that nobody had noticed`);
  if (wrong) parts.push(wrong === 1 ? "one false alarm" : `${wrong} false alarms`);
  if (unread) parts.push(unread === 1 ? "one thing I still have to read" : `${unread} things I still have to read`);
  return new Intl.ListFormat("en").format(parts);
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
  const cases = rows.map(({ dataset }) => ({
    pull: dataset.pull,
    bug: "bug" in dataset,
    besides: dataset.besides,
  }));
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
