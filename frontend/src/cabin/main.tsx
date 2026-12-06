import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/atkinson-hyperlegible-next/400.css";
import "@fontsource/atkinson-hyperlegible-next/500.css";
import "@fontsource/atkinson-hyperlegible-next/600.css";
import "@fontsource/barlow-semi-condensed/500.css";
import "@fontsource/barlow-semi-condensed/600.css";
import "@fontsource/atkinson-hyperlegible-mono/400.css";
import "./cabin.css";
import CabinApp from "./CabinApp";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <CabinApp />
  </StrictMode>,
);
