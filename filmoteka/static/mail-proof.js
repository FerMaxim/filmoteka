const form = document.querySelector("#mail-proof");
form.elements.token.value = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
