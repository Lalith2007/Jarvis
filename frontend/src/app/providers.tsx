import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "react-hot-toast";

import { AppRouter } from "./router";
import { VoiceRuntimeContext } from './voice-runtime';
import { useJarvisVoiceRuntime } from '../hooks/use-jarvis-voice-runtime';

const queryClient = new QueryClient({
    defaultOptions: {
        queries: {
            retry: 1,
            refetchOnWindowFocus: false,
            staleTime: 30_000,
        },
    },
});

console.log("[DIAGNOSIS] providers.tsx executes");

export function AppProviders() {
    const voice = useJarvisVoiceRuntime();
    console.log("[DIAGNOSIS] AppProviders component renders");
    return (
        <QueryClientProvider client={queryClient}>
            <VoiceRuntimeContext.Provider value={voice}>
                <AppRouter />
            </VoiceRuntimeContext.Provider>
            <Toaster position="bottom-right" toastOptions={{ className: "jarvis-toast" }} />
        </QueryClientProvider>
    );
}
