import { createFileRoute, Link, Outlet, useNavigate } from "@tanstack/react-router";
import { useEffect, type ReactNode } from "react";
import { ClipboardList, Loader2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { protocolErrorMessage, useProtocolAccess } from "@/lib/protocols/queries";

export const Route = createFileRoute("/protocol-builder")({
  component: ProtocolBuilderLayout,
});

function CenteredState({ children }: { children: ReactNode }) {
  return <div className="mx-auto flex max-w-lg flex-col items-center px-4 py-28">{children}</div>;
}

function ProtocolBuilderLayout() {
  const navigate = useNavigate();
  const { isLoading: authLoading, isAuthenticated } = useAuth();
  const access = useProtocolAccess();

  useEffect(() => {
    if (!authLoading && !isAuthenticated) void navigate({ to: "/login" });
  }, [authLoading, isAuthenticated, navigate]);

  let content: ReactNode;
  if (authLoading || !isAuthenticated || (!access.data && !access.isError)) {
    content = (
      <CenteredState>
        <Loader2 className="size-5 animate-spin text-primary" aria-hidden />
        <p className="mt-3 text-sm text-muted-foreground">Opening Protocol Builder…</p>
      </CenteredState>
    );
  } else if (!access.data) {
    content = (
      <CenteredState>
        <GlassCard className="w-full p-8 text-center">
          <p className="text-lg font-semibold text-foreground">Protocol Builder didn't load</p>
          <p className="mt-2 text-sm text-muted-foreground">
            {protocolErrorMessage(access.error, "The server didn't answer.")}
          </p>
          <Button className="mt-5" onClick={() => void access.refetch()}>
            Try again
          </Button>
        </GlassCard>
      </CenteredState>
    );
  } else if (!access.data.allowed) {
    content = (
      <CenteredState>
        <GlassCard className="w-full p-8 text-center">
          <span className="mx-auto grid size-12 place-items-center rounded-full bg-muted text-muted-foreground">
            <ClipboardList className="size-5" aria-hidden />
          </span>
          <p className="mt-4 text-lg font-semibold text-foreground">
            Protocol Builder isn't available for your account
          </p>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            Ask an owner or admin of your organization if you need it.
          </p>
          <Button asChild variant="outline" className="mt-5">
            <Link to="/chat">Back to Chat Council</Link>
          </Button>
        </GlassCard>
      </CenteredState>
    );
  } else {
    content = <Outlet />;
  }

  return <AppShell>{content}</AppShell>;
}
