import { useQuery } from '@tanstack/react-query';
import { useContext } from 'react';
import { VoiceRuntimeContext } from '../app/voice-runtime';
import { apiClient } from '../api/client';
import { mapDashboardResponse } from '../api/dto';
import type { MappedDashboardSnapshot, RawDashboardResponse, MappedDiagnosticsSnapshot, RawDiagnosticsResponse } from '../api/dto';
import { mapDiagnosticsResponse } from '../api/dto';

export type { MappedDashboardSnapshot, MappedDiagnosticsSnapshot };

function useBackendAvailable() {
  const voice = useContext(VoiceRuntimeContext);
  return !voice?.supported || voice.nativeVoice?.backendReady === true;
}

export function useDashboardSnapshot() {
  return useQuery<MappedDashboardSnapshot>({
    enabled: useBackendAvailable(),
    queryKey: ['dashboard'],
    queryFn: async () => {
      const response = await apiClient.get<RawDashboardResponse>('/dashboard');
      // Map once at the boundary; all consumers receive camelCase
      return mapDashboardResponse(response.data);
    },
    staleTime: 2000,
    refetchInterval: 2000,
    refetchOnWindowFocus: true,
  });
}

export function useDiagnostics() {
  return useQuery<MappedDiagnosticsSnapshot>({
    enabled: useBackendAvailable(),
    queryKey: ['diagnostics'],
    queryFn: async () => {
      const response = await apiClient.get<RawDiagnosticsResponse>('/diagnostics/system');
      return mapDiagnosticsResponse(response.data);
    },
    staleTime: 2000,
    refetchInterval: 2000,
    refetchOnWindowFocus: true,
  });
}
