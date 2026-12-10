try {
    var savedTheme = localStorage.getItem("sk-theme");
    if (savedTheme === "dark") document.documentElement.setAttribute("data-theme", "dark");
    var savedMotion = localStorage.getItem("cg-motion");
    if (savedMotion === "off") document.documentElement.setAttribute("data-motion", "off");
    var themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) themeMeta.setAttribute("content", savedTheme === "dark" ? "#17152a" : "#f2ebdf");
  } catch (e) {}
