import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import NotFound from "@/pages/NotFound";
import { Route, Switch } from "wouter";
import ErrorBoundary from "./components/ErrorBoundary";
import TMPAuthGate from "./components/TMPAuthGate";
import { ThemeProvider } from "./contexts/ThemeContext";
import { TMPAuthProvider } from "./lib/tmp-auth";
import Home from "./pages/Home";
import TMPCloud from "./pages/TMPCloud";
import TMPMail from "./pages/TMPMail";
import TMPMinecraft from "./pages/TMPMinecraft";

function Router() {
  if (typeof window !== "undefined") {
    const hostname = window.location.hostname.toLowerCase();
    if (hostname === "cloud.tmpserver.com") return <TMPCloud />;
    if (hostname === "mail.tmpserver.com") return <TMPMail />;
    if (hostname === "minecraft.tmpserver.com") return <TMPMinecraft />;
  }
  return <Switch>
    <Route path="/" component={Home} />
    <Route path="/404" component={NotFound} />
    <Route component={NotFound} />
  </Switch>;
}

export default function App() {
  return <ErrorBoundary>
    <ThemeProvider defaultTheme="dark">
      <TMPAuthProvider>
        <TooltipProvider>
          <Toaster />
          <TMPAuthGate><Router /></TMPAuthGate>
        </TooltipProvider>
      </TMPAuthProvider>
    </ThemeProvider>
  </ErrorBoundary>;
}
