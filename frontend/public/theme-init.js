(function () {
  try {
    var k = "finintel:theme:v1";
    var p = localStorage.getItem(k);
    var m =
      window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    var d = p === "dark" || (p === "system" && m);
    var r = document.documentElement;
    if (d) {
      r.classList.add("dark");
      r.setAttribute("data-theme", "dark");
      r.style.colorScheme = "dark";
    } else {
      r.classList.remove("dark");
      r.setAttribute("data-theme", "light");
      r.style.colorScheme = "light";
    }
  } catch {
    // Ignore storage access errors in restricted browsing contexts.
  }
})();
