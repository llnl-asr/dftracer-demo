// Injected at the top of DFDashboard's index.html when the base image is built.
// Behind Jupyter's proxy the dashboard lives under a prefix such as /user/ana/dfdashboard/
// or /proxy/5006/, while the app's built-in paths start at /. Point the relative asset URLs,
// the router and the API calls at that prefix. Served directly (docker -p 5006) it does nothing.
(function () {
  var m = location.pathname.match(/^(.*?\/(?:dfdashboard|proxy\/(?:absolute\/)?\d+))(?:\/|$)/);
  var base = m ? m[1] : "";
  document.write('<base href="' + base + '/">');
  if (base) window.__DFTRACER__ = { apiBase: base, base: base };
})();
