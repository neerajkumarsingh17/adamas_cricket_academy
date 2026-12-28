import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { parentApi } from '../api/parent'

export function useMyChildren() {
  // A parent's linked children change only via the office — cache for 5
  // min instead of refetching on every page visit / tab focus.
  return useQuery({
    queryKey: ['parent', 'children'],
    queryFn: parentApi.children,
    staleTime: 5 * 60_000,
  })
}

export function useMyChild(id: string | undefined) {
  return useQuery({
    queryKey: ['parent', 'children', id],
    queryFn: () => parentApi.child(id as string),
    enabled: !!id,
  })
}

export function useChildPayments(id: string | undefined, year?: number) {
  return useQuery({
    queryKey: ['parent', 'children', id, 'payments', year ?? 'current'],
    queryFn: () => parentApi.childPayments(id as string, year),
    enabled: !!id,
    staleTime: 15_000, // same as the student's own useMyPayments
    placeholderData: keepPreviousData,
  })
}

export function useParentSettings() {
  return useQuery({ queryKey: ['parent', 'settings'], queryFn: parentApi.settings })
}

export function useUpdateParentSettings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: parentApi.updateSettings,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['parent', 'settings'] }),
  })
}
