import { AppProviders } from "./app/providers";

console.log(`[TIMELINE] ${Date.now()} App.tsx executes`);

export function App() {
    return (
        <AppProviders />
    );
}

