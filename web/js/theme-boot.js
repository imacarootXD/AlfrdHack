// Sets the theme before first paint. ?theme=ink or ?theme=paper wins and is remembered.
(function () {
  var KEY = 'ledgerflow.theme';
  var theme = null;
  try {
    var asked = new URLSearchParams(location.search).get('theme');
    if (asked === 'ink' || asked === 'paper') localStorage.setItem(KEY, asked);
    theme = localStorage.getItem(KEY);
  } catch (e) { /* private mode: paper theme for this visit */ }
  if (theme === 'ink') document.documentElement.setAttribute('data-theme', 'ink');
}());
