import "react-native-gesture-handler";

import { PendingCheckInsProvider } from "./src/hooks/usePendingCheckIns";
import AppRouter from "./src/router/AppRouter";

export default function App() {
  return (
    <PendingCheckInsProvider>
      <AppRouter />
    </PendingCheckInsProvider>
  );
}
