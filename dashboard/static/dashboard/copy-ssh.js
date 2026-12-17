const button = document.getElementById("copy-ssh-command");
const command = document.getElementById("ssh-command");
const result = document.getElementById("ssh-copy-status");

if (button && command && result) {
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(command.textContent);
      result.textContent = "SSH command copied.";
    } catch {
      const selection = window.getSelection();
      if (selection) {
        const range = document.createRange();
        range.selectNodeContents(command);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      result.textContent = "Copy the selected command manually.";
    }
  });
  button.hidden = false;
}
