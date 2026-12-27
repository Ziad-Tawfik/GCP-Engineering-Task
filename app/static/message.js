const heading = document.getElementById("message");
const retry = document.getElementById("retry");

async function loadMessage() {
    retry.hidden = true;
    heading.textContent = "Loading…";
    try {
        const response = await fetch("/api/message", {signal: AbortSignal.timeout(20000)});
        if (!response.ok) throw new Error();
        heading.textContent = (await response.json()).message;
    } catch {
        heading.textContent = "Message unavailable";
        retry.hidden = false;
    }
}

retry.addEventListener("click", loadMessage);
loadMessage();
