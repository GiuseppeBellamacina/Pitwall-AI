import { createRoot } from "react-dom/client";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { FullScreen } from "./components/FullScreen";
import "@fontsource/barlow/400.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-condensed/500.css";
import "@fontsource/barlow-condensed/700.css";
import "./styles/index.css";

// Last line of defense: an unexpected render error shows a recoverable screen instead of a blank page.
createRoot(document.getElementById("root")!).render(
  <ErrorBoundary
    fallback={(error) => (
      <FullScreen kind="error" title="Qualcosa è andato storto" action={{ label: "Ricarica la pagina", onClick: () => location.reload() }}>
        <p>L'interfaccia ha incontrato un errore inatteso. I dati della gara sul server non sono stati toccati.</p>
        <p className="screen-detail">{error.message}</p>
      </FullScreen>
    )}
  >
    <App />
  </ErrorBoundary>,
);
