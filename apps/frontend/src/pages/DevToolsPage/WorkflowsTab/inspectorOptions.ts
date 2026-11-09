// The two option ladders the transform/condition forms draw and apply() reads back
// to build a subtitle. A leaf: it imports nothing, so the modules sharing it cannot
// form a cycle, and the label a form shows can never drift from the one apply writes.

  const OPS = [['dedupe', 'Remove duplicates'], ['filter', 'Keep only matching'],
               ['sort', 'Sort'], ['take', 'Take the first N'], ['count', 'Count them'],
               ['pick', 'Keep only these fields']] as const
  const COMPARATORS = [['not_empty', 'is not empty'], ['empty', 'is empty'],
                       ['equals', 'is'], ['not_equals', 'is not'],
                       ['gt', 'is more than'], ['lt', 'is less than'],
                       ['contains', 'contains'], ['is_true', 'is true']] as const
  const needsValue = (cmp: string) => !['empty', 'not_empty', 'is_true'].includes(cmp)
  // What a fresh step shows selected — and so what it must be created with.
  const DEFAULT_OP = OPS[0][0]
  const DEFAULT_COMPARATOR = COMPARATORS[0][0]

export { COMPARATORS, DEFAULT_COMPARATOR, DEFAULT_OP, OPS, needsValue }
