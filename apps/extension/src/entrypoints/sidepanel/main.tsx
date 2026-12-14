import React from "react";
import ReactDOM from "react-dom/client";
import "@sniffcast/ui/globals.css";
import { App } from "@/App";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App surface="sidepanel" />
  </React.StrictMode>
);
