import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { rolesApi, type MatrixGrant, type PermissionMatrix } from '../api/roles'

const KEY = ['iam', 'permission-matrix']

export function usePermissionMatrix() {
  return useQuery({
    queryKey: KEY,
    queryFn: rolesApi.matrix,
    staleTime: 30_000,
  })
}

type Toggle =
  { kind: 'grant'; role: string; permission: string } | { kind: 'revoke'; grant: MatrixGrant }

// Ticks and unticks show at once (optimistic), then the server's answer
// replaces the guess — or the cell snaps back if the server refused.
export function useToggleGrant() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (toggle: Toggle) =>
      toggle.kind === 'grant'
        ? rolesApi.grant(toggle.role, toggle.permission)
        : rolesApi.revoke(toggle.grant.id),

    onMutate: async (toggle) => {
      await queryClient.cancelQueries({ queryKey: KEY })
      const previous = queryClient.getQueryData<PermissionMatrix>(KEY)
      if (previous) {
        const grants =
          toggle.kind === 'grant'
            ? [
                ...previous.grants,
                {
                  id: `pending-${toggle.role}-${toggle.permission}`,
                  role: toggle.role,
                  permission: toggle.permission,
                  scope: 'all' as const,
                },
              ]
            : previous.grants.filter((g) => g.id !== toggle.grant.id)
        queryClient.setQueryData<PermissionMatrix>(KEY, {
          ...previous,
          grants,
        })
      }
      return { previous }
    },

    onError: (_error, _toggle, context) => {
      if (context?.previous) queryClient.setQueryData(KEY, context.previous)
    },

    onSettled: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  })
}
