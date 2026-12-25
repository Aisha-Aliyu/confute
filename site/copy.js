// The button is hidden in the page, because it does nothing without this script.
const button = document.querySelector("button");
const label = button.textContent;

button.hidden = !navigator.clipboard;
button.addEventListener("click", async () => {
  const workflow = document.querySelector("#workflow").textContent;
  try {
    await navigator.clipboard.writeText(`${workflow}\n`);
    button.textContent = "Copied";
  } catch {
    button.textContent = "Couldn't copy it";
  }
  setTimeout(() => {
    button.textContent = label;
  }, 2000);
});
