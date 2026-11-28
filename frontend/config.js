// Configure your deployed Vercel Backend URL here before deploying frontend/
(function () {
  const PRODUCTION_API_URL = "https://flight-management-system-ashy.vercel.app";
  const isLocal = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
  window.SKYBOUND_API_URL = isLocal ? "http://localhost:8081" : PRODUCTION_API_URL;
})();
