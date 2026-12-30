import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";
import App from "@/App";

const root = ReactDOM.createRoot(document.getElementById("root"));
const monitor = window.location.pathname.replace(/\/$/, "") === "/astra-latency-monitor";
const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
const Monitor = React.lazy(() => import("./components/charts/AstraLatencyMonitor"));
root.render(
  <React.StrictMode>
    {monitor ? (loopback
      ? <React.Suspense fallback={null}><Monitor /></React.Suspense>
      : <p>This monitor is available on localhost only.</p>) : <App />}
  </React.StrictMode>,
);
