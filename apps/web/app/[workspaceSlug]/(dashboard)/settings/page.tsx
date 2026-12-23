import { SettingsPage } from "@multica/views/settings";

export default async function Page({ params }: { params: Promise<{ workspaceSlug: string }> }) {
  const { workspaceSlug } = await params;
  const trainingEnabled = workspaceSlug === (process.env.PI_TRAINING_WORKSPACE_SLUG || "workspace");
  return <SettingsPage nativeTraining={process.env.PI_NATIVE_TRAINING === "1"} capabilityTagsEnabled trainingEnabled={trainingEnabled} />;
}
