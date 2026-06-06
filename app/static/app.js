// Toggle inline panels (upload box, new folder, add member).
document.addEventListener("click", function (event) {
  var trigger = event.target.closest("[data-toggle]");
  if (!trigger) return;
  var panel = document.getElementById(trigger.getAttribute("data-toggle"));
  if (panel) panel.classList.toggle("hidden");
});

// Prompt for a new name before submitting a rename form.
function promptRename(form) {
  var button = form.querySelector("button[data-current]");
  var current = button ? button.getAttribute("data-current") : "";
  var name = window.prompt("Rename to:", current);
  if (!name || name === current) return false;
  form.querySelector('input[name="new_name"]').value = name;
  return true;
}

// Prompt for a new password before submitting a reset form.
function promptPassword(form) {
  var pw = window.prompt("Enter a new password for this member:");
  if (!pw) return false;
  form.querySelector('input[name="password"]').value = pw;
  return true;
}
