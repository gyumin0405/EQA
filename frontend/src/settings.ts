// Whether this server is the public demo (backend/eqa/public.py), and its limits.
import { useQuery } from '@tanstack/react-query'

export interface Settings {
  public: boolean
  questions_per_visitor?: number
  curator_off?: boolean
}

export function useSettings(): Settings {
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: async (): Promise<Settings> => {
      const response = await fetch('/api/settings')
      return response.ok ? response.json() : { public: false }
    },
    staleTime: Infinity,
  })
  return settings.data ?? { public: false }
}
