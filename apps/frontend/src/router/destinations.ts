import type { IconName } from "../components/ui/Icon";
import type { RootStackParamList } from "./AppRouter";

type Destination = { name: keyof RootStackParamList; label: string; icon: IconName };

// Persist route names so wording changes never invalidate a saved selection.
export const tabs = [
  { name: "Diary", label: "Diary", icon: "book" },
  { name: "Dashboard", label: "Trends", icon: "trends" },
  { name: "Health", label: "Health", icon: "health" },
  { name: "Settings", label: "Settings", icon: "settings" }
] as const satisfies readonly Destination[];

export type TabName = (typeof tabs)[number]["name"];

export const startDestinations = [
  ...tabs,
  { name: "QuickCapture", label: "Check in", icon: "plus" }
] as const satisfies readonly Destination[];

export type StartDestination = (typeof startDestinations)[number]["name"];
export const defaultStart = "Diary" satisfies StartDestination;

export function resolveStart(value: unknown): StartDestination {
  return startDestinations.find(({ name }) => name === value)?.name ?? defaultStart;
}
