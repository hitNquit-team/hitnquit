import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ExitAnswers } from "../api/client";

export const useSetup = () => useQuery({ queryKey: ["setup"], queryFn: api.setup });

export const useHistory = () => useQuery({ queryKey: ["history"], queryFn: api.history });

export const useExits = () => useQuery({ queryKey: ["exits"], queryFn: api.exits });

/** Recording or undoing an exit changes the history: everything built on it is read again. */
function useHistoryChange<T>(change: (value: T) => Promise<void>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSettled: () => Promise.all([
      client.invalidateQueries({ queryKey: ["setup"] }),
      client.invalidateQueries({ queryKey: ["exits"] }),
      client.invalidateQueries({ queryKey: ["history"] }),
    ]),
  });
}

export const useRecordExit = () => useHistoryChange((answers: ExitAnswers) => api.recordExit(answers));
export const useUndoExit = () => useHistoryChange((employeeId: string) => api.undoExit(employeeId));
