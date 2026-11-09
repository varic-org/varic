import { colors } from '../../../design-system'
import { Button } from '@varic/ui'

export function RefreshButton({ loading, onClick }: { loading: boolean; onClick: () => void }) {
  return (
    <>
      <style>{`@keyframes dt-spin { to { transform: rotate(360deg); } }`}</style>
      <Button
        onClick={onClick}
        disabled={loading}
        title="Refresh board"
        display="flex"
        alignItems="center"
        justifyContent="center"
        w="28px"
        h="28px"
        minH="28px"
        px="0"
        borderRadius="6px"
        border={`1px solid ${colors.border}`}
        bg="transparent"
        color={colors.muted}
        cursor={loading ? 'not-allowed' : 'pointer'}
        opacity={loading ? 0.5 : 1}
        flexShrink={0}
        transition="color 0.15s, border-color 0.15s"
        _hover={loading ? {} : { color: colors.accent, borderColor: `${colors.accent}66` }}
      >
        {/* Refresh/rotate SVG icon */}
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          // eslint-disable-next-line react/forbid-dom-props -- toggles the dt-spin keyframe animation on a raw <svg>; no Chakra style prop applies
          style={loading ? { animation: 'dt-spin 0.7s linear infinite' } : undefined}
        >
          <path d="M13.5 8A5.5 5.5 0 1 1 10 3.07" />
          <polyline points="10 1 13.5 3.07 10 5.14" />
        </svg>
      </Button>
    </>
  )
}
