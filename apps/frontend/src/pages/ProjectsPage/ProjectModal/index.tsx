import { Box, Flex, Text, Modal, Button } from '@varic/ui'
import { Stepper } from './Stepper'
import type { ProjectModalProps } from './types'
import { useProjectModalState } from './state'
import { buildFields } from './fields'
import { MY_MODEL_CAPTION } from './MyModelFields'
import { buildSteps } from './steps'

export function ProjectModal({
  isOpen,
  onClose,
  onSubmit,
  initialValues,
}: ProjectModalProps) {
  const s = useProjectModalState({ isOpen, onClose, onSubmit, initialValues })
  const f = buildFields(s)
  const { projectStep, configureStep, connBanner, submitBanner } = buildSteps(s, f)
  const {
    isEditMode, isValid, submitting, handleSubmit, steps, stepIdx, setStepIdx, currentStep,
    isLastStep, canAdvance, nextButtonRef,
  } = s
  const { nameField, editRepoField } = f

  // ── Edit mode: simple single-panel modal ─────────────────────────────────
  if (isEditMode) {
    return (
      <Modal open={isOpen} onOpenChange={(open) => { if (!open) onClose() }} size="sm" aria-label="Edit Project">
        <Modal.Header>
          <Modal.Title>Edit project</Modal.Title>
        </Modal.Header>
        <Modal.Body>
          <Flex direction="column" gap="16px">
            {nameField(false)}
            {/* The picker when this project's grant can list repositories, today's free-text
                box otherwise — `fields.tsx`. It used to be an inline `<Input>` here, which is
                why none of Connect GitHub ever reached editing. */}
            {editRepoField}
            {submitBanner}
          </Flex>
        </Modal.Body>
        <Modal.Footer>
          <Button variant="outline" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button disabled={!isValid || submitting} onClick={handleSubmit}>
            {submitting ? 'Saving…' : 'Save'}
          </Button>
        </Modal.Footer>
      </Modal>
    )
  }

  // ── Create mode: stepped wizard ───────────────────────────────────────────
  const stepBody = currentStep === 'Project' ? projectStep : configureStep

  return (
    <Modal open={isOpen} onOpenChange={(open) => { if (!open) onClose() }} size="3xl" aria-label="Create New Project">
      <Modal.Header>
        <Box>
          <Modal.Title>Create new project</Modal.Title>
          <Text textStyle="caption" color="fg.muted" mt="2px">
            Set it up once — you can change everything later.
          </Text>
        </Box>
        {/* Every other modal in the app has this; this one was missing it, so
            the only ways out were Esc or a click outside. */}
        <Modal.CloseButton aria-label="Close create project" />
      </Modal.Header>

      <Stepper steps={steps} current={stepIdx} />

      <Modal.Body>
        {stepBody}
        {isLastStep && connBanner}
        {isLastStep && submitBanner}
      </Modal.Body>

      <Modal.Footer>
        <Flex flex="1" align="center" justify="space-between">
          {stepIdx === 0 ? (
            <Button variant="outline" onClick={onClose} disabled={submitting}>Cancel</Button>
          ) : (
            <Button variant="outline" onClick={() => setStepIdx((i) => Math.max(0, i - 1))} disabled={submitting}>
              ← Back
            </Button>
          )}
          {isLastStep ? (
            <Button disabled={!isValid || submitting} onClick={handleSubmit}
              aria-describedby={s.showMyModel && !s.myModel.payload ? MY_MODEL_CAPTION : undefined}>
              {submitting ? 'Creating…' : 'Create project'}
            </Button>
          ) : (
            <Button ref={nextButtonRef} disabled={!canAdvance || submitting}
              onClick={() => setStepIdx((i) => Math.min(steps.length - 1, i + 1))}>
              Next →
            </Button>
          )}
        </Flex>
      </Modal.Footer>
    </Modal>
  )
}
