// Configure your deployed Vercel Backend URL here before deploying frontend/
(function () {
  const PRODUCTION_API_URL = "https://your-skybound-backend.vercel.app";
  const isLocal = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
  window.SKYBOUND_API_URL = isLocal ? "http://localhost:8081" : PRODUCTION_API_URL;
})();
