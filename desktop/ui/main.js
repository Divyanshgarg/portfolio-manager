// The bundled loading/error page. It polls the shell's `status` command; the
// shell itself navigates the window to the sidecar's UI once it is ready.
const { invoke } = window.__TAURI__.core;
const POLL_MS = 300;
let shown = "";

function render(status) {
  const key = JSON.stringify(status);
  if (key === shown) return;
  shown = key;
  const isError = status.state === "error";
  document.getElementById("starting").hidden = isError;
  document.getElementById("error").hidden = !isError;
  if (!isError) return;
  document.getElementById("error-title").textContent = status.title;
  const detail = document.getElementById("error-detail");
  detail.textContent = status.detail;
  detail.hidden = !status.detail;
  const backup = document.getElementById("error-backup");
  backup.textContent = status.backup ? `Backup taken before the upgrade:\n${status.backup}` : "";
  backup.hidden = !status.backup;
  document.title = `Ledger — ${status.title}`;
}

async function poll() {
  try {
    render(await invoke("status"));
  } catch (e) {
    render({ state: "error", title: "Ledger could not start", detail: String(e) });
    return;
  }
  setTimeout(poll, POLL_MS);
}

document.getElementById("open-logs").addEventListener("click", async () => {
  const failed = document.getElementById("open-logs-failed");
  try {
    await invoke("open_logs");
    failed.hidden = true;
  } catch (e) {
    failed.textContent = `Could not open the logs folder: ${e}`;
    failed.hidden = false;
  }
});

poll();
