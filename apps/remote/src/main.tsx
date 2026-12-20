import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "@sniffcast/ui/globals.css";
import { RemoteApp } from "./RemoteApp";

const container = document.getElementById("root");
if (container) {
  createRoot(container).render(
    <StrictMode>
      <BrowserRouter>
        <RemoteApp />
      </BrowserRouter>
    </StrictMode>
  );
}
