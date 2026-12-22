export const OUTPUT = {
  schema: { type: 'object' },
  render: (_args, value) => [{
    type: 'text',
    text: JSON.stringify(value),
  }],
}

const AXES = {
  type: 'array',
  description: 'Projection axes. Each axis has a key and a question.',
  items: {
    type: 'object',
    properties: {
      key: { type: 'string' },
      question: { type: 'string' },
      cost: { type: 'integer', minimum: 1 },
      fields: { type: 'array', items: { type: 'string' } },
    },
    additionalProperties: false,
    required: ['key', 'question'],
  },
}

const PARAMETERS = {
  type: 'object',
  properties: {
    subject: { type: 'string', description: 'Stable subject name for this projection.' },
    goals: {
      type: 'array',
      description: 'Keys from this task’s axes to check against evidence. Do not use a free-form conclusion.',
      items: { type: 'string' },
    },
    axes: {
      ...AXES,
      description: 'Derive observation questions from this task. Each axis asks for one verifiable value.',
    },
    axis_specs: {
      type: 'array',
      description: 'Optional metadata specs used by the axis quality gate.',
      items: { type: 'object' },
    },
    quality_store: {
      type: 'object',
      description: 'Optional AxisQualityStore state used to filter explicit axes.',
    },
    include_unrated: { type: 'boolean' },
    minimum_axis_score: { type: 'number', minimum: 0, maximum: 1 },
    documents: {
      type: 'object',
      description: 'Original evidence text under distinct source keys. Preserve conflicting accounts separately.',
      additionalProperties: { type: 'string' },
    },
    facts: {
      type: 'object',
      description: 'Independent, established inputs only. These skip source extraction and quotation.',
    },
    revision: { type: 'string', description: 'Evidence revision label.' },
    task_id: { type: 'string', description: 'Durable task identifier.' },
    invocation_id: { type: 'string', description: 'Reuse only when retrying the same projection.' },
    actor_id: { type: 'string', description: 'Agent producing this projection.' },
    material_version: { type: 'string', description: 'Version of the source material.' },
    version: { type: 'string', description: 'Version of the projection domain.' },
    workspace: { type: 'string', description: 'Workspace label for the runtime bundle.' },
  },
  required: ['subject', 'goals'],
  additionalProperties: false,
}

const ARCHITECTURE_PARAMETERS = {
  type: 'object',
  properties: {
    layers: {
      type: 'array',
      description: 'Optional list of layer keys to keep (e.g. kernel, reasoning).',
      items: { type: 'string' },
    },
  },
  required: [],
  additionalProperties: false,
}

const EVIDENCE_PARAMETERS = {
  type: 'object',
  properties: {
    bundles: {
      type: 'array',
      description: 'Prior lantern_project bundle objects to index.',
      items: { type: 'object' },
    },
    filters: {
      type: 'object',
      description: 'Optional find_evidence / find_claim filters.',
      properties: {
        evidence: { type: 'object' },
        claims: { type: 'object' },
      },
      additionalProperties: false,
    },
  },
  required: ['bundles'],
  additionalProperties: false,
}

const DISTILL_PARAMETERS = {
  type: 'object',
  properties: {
    subject: { type: 'string', description: 'Subject for the distilled memory.' },
    goals: { type: 'array', items: { type: 'string' } },
    axes: AXES,
    facts: { type: 'object', description: 'Known observation values.' },
    version: { type: 'string', description: 'Domain version label.' },
    replay: { type: 'boolean', description: 'Re-derive each goal from the distilled memory.' },
    withhold: {
      description: 'Axis key or list of axis keys to withhold and re-check.',
      oneOf: [{ type: 'string' }, { type: 'array', items: { type: 'string' } }],
    },
    store_key: {
      type: 'string',
      description: 'Optional durable key. Requires bundle config.stateDir.',
    },
    restore: {
      type: 'boolean',
      description: 'Load and verify a previously stored distill memory.',
    },
  },
  required: [],
  anyOf: [
    { required: ['subject', 'goals', 'axes', 'facts'] },
    { required: ['store_key', 'restore'] },
  ],
  additionalProperties: false,
}

const AXIS_SPEC = {
  type: 'object',
  properties: {
    axis: {
      type: 'object',
      properties: {
        key: { type: 'string' },
        question: { type: 'string' },
        cost: { type: 'integer', minimum: 1 },
        fields: { type: 'array', items: { type: 'string' } },
      },
      required: ['key', 'question'],
    },
    version: { type: 'string', description: 'Spec version label.' },
    domains: { type: 'array', items: { type: 'string' }, description: 'Horizontal knowledge domains this axis belongs to.' },
    angles: { type: 'array', items: { type: 'string' }, description: 'Abstract projection angles this axis applies.' },
    applicability: { type: 'array', items: { type: 'string' }, description: 'Scenarios where this axis is applicable.' },
    evidence_policy: {
      type: 'string',
      enum: ['source_required', 'source_optional', 'derived_only'],
      description: 'Evidence policy. Typical value: source_required.',
    },
  },
  // AxisSpec.from_dict requires an exact six-key payload; partial or extra keys fail.
  required: ['axis', 'version', 'domains', 'angles', 'applicability', 'evidence_policy'],
  additionalProperties: false,
}

const AXIS_QUALITY_PARAMETERS = {
  type: 'object',
  properties: {
    store: { type: 'object' },
    policy: { type: 'object' },
    specs: { type: 'array', items: AXIS_SPEC },
    feedback: { type: 'array', items: { type: 'object' } },
    statuses: { oneOf: [{ type: 'object' }, { type: 'array', items: { type: 'object' } }] },
    filter: { type: 'object' },
  },
  required: [],
  additionalProperties: false,
}

const RELATIONS_PARAMETERS = {
  type: 'object',
  properties: {
    counts: { type: 'array', items: { type: 'integer', minimum: 1 } },
    errors: { type: 'array', items: { type: 'integer', minimum: 0 } },
  },
  required: ['counts', 'errors'],
  additionalProperties: false,
}

const PARTITION_IDENTITY_SCHEMA = {
  type: 'object',
  properties: {
    source: { type: 'string', minLength: 1 },
    version: { type: 'string', minLength: 1 },
    fingerprint: { type: 'string', minLength: 1 },
  },
  required: ['source', 'version', 'fingerprint'],
  additionalProperties: false,
}

const RESEARCH_PARAMETERS = {
  type: 'object',
  properties: {
    study: { type: 'string', enum: ['feedback', 'recursion', 'budget', 'interaction', 'review'] },
  },
  required: ['study'],
  additionalProperties: false,
}

const REVIEW_OPERATION_PARAMETERS = {
  type: 'object',
  $defs: {
    partitionIdentity: PARTITION_IDENTITY_SCHEMA,
    principle: {
      type: 'object',
      properties: {
        key: { type: 'string', minLength: 1 },
        discipline: { type: 'string', minLength: 1 },
        premise: { type: 'string', minLength: 1 },
        condition: { type: 'string', minLength: 1 },
        prediction: { type: 'string', minLength: 1 },
        refutation: { type: 'string', minLength: 1 },
        source: { type: 'string', minLength: 1 },
      },
      required: ['key', 'discipline', 'premise', 'condition', 'prediction', 'refutation', 'source'],
      additionalProperties: false,
    },
    candidate: {
      type: 'object',
      properties: {
        key: { type: 'string', minLength: 1 },
        template: { type: 'string', enum: ['ratio', 'difference', 'product', 'order', 'before', 'is', 'cut'] },
        inputs: { type: 'array', minItems: 1, items: { type: 'array', minItems: 2, maxItems: 2, items: { type: 'string', minLength: 1 } } },
        output: { type: 'array', minItems: 2, maxItems: 2, items: { type: 'string', minLength: 1 } },
        input_scope: { type: 'string', minLength: 1 },
        input_keys: { type: 'array', uniqueItems: true, items: { type: 'string', minLength: 1 } },
        catalog_fingerprint: { type: 'string', minLength: 1 },
        output_scope: { type: 'string', minLength: 1 },
        principle: { $ref: '#/$defs/principle' },
        rationale: { type: 'string', minLength: 1 },
        source_scope: { type: 'string', minLength: 1 },
        partitions: { type: 'array', minItems: 1, items: { $ref: '#/$defs/partitionIdentity' } },
        status: { type: 'string', enum: ['proposed', 'validated', 'dormant', 'rejected', 'superseded'] },
        rejected_reason: { type: 'string' },
      },
      required: ['key', 'template', 'inputs', 'output', 'input_scope', 'output_scope', 'principle', 'rationale', 'source_scope', 'partitions'],
      additionalProperties: false,
    },
  },
  properties: {
    candidate: { $ref: '#/$defs/candidate' },
    operators: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          key: { type: 'string' },
          inputs: { type: 'array', items: { type: 'array', items: { type: 'string' } } },
          input_scope: { type: 'string' },
          output_scope: { type: 'string' },
          principle: { $ref: '#/$defs/principle' },
          output: { type: 'array', items: { type: 'string' } },
        },
      },
    },
  },
  required: ['candidate'],
  additionalProperties: false,
}

const CONDITIONS_PARAMETERS = {
  type: 'object',
  $defs: { partitionIdentity: PARTITION_IDENTITY_SCHEMA },
  properties: {
    mode: { type: 'string', enum: ['reduce', 'plan'] },
    fit_counts: { type: 'array', items: { type: 'integer', minimum: 1 } },
    fit_errors: { type: 'array', items: { type: 'integer', minimum: 0 } },
    validation_counts: { type: 'array', items: { type: 'integer', minimum: 1 } },
    validation_errors: { type: 'array', items: { type: 'integer', minimum: 0 } },
    fit_sample_ids: { type: 'array', uniqueItems: true, items: { type: 'string', minLength: 1 } },
    validation_sample_ids: { type: 'array', uniqueItems: true, items: { type: 'string', minLength: 1 } },
    cut_keys: { type: 'array', items: { type: 'string' } },
    projected: { type: 'array', items: { type: 'integer', minimum: 1 } },
    objective: { type: 'string', enum: ['exact', 'sign', 'validated'] },
    min_support: { type: 'integer', minimum: 1 },
    search_limit: { type: 'integer', minimum: 1 },
    observed: { type: 'object' },
    budget: { type: 'integer', minimum: 0 },
    candidates: { type: 'array', items: { type: 'object' } },
    calibrate_key: {
      type: 'string',
      description: 'Generate a candidate benefit from the frozen reduction (no caller value).',
    },
    calibrate_cost: { type: 'integer', minimum: 1, description: 'Optional candidate cost override.' },
    calibrate_source_scope: { type: 'string', description: 'Optional source scope for the generated candidate.' },
    fit_partition: { $ref: '#/$defs/partitionIdentity' },
    validation_partition: { $ref: '#/$defs/partitionIdentity' },
    test_partition: { $ref: '#/$defs/partitionIdentity' },
    allow_internal_validation: {
      type: 'boolean',
      description: 'Explicitly accept same-source validation as internal consistency only.',
    },
  },
  required: [],
  additionalProperties: false,
}

export const TOOLS = [
  {
    operation: 'project', parameters: PARAMETERS,
    description: 'Check task-specific observation axes against sources with the current DSH Agent model. Derive the axes from the user’s question before calling.',
  },
  {
    operation: 'architecture', parameters: ARCHITECTURE_PARAMETERS,
    description: 'List Lantern canonical functional layers, boundaries and public entrypoints as data.',
  },
  {
    operation: 'evidence', parameters: EVIDENCE_PARAMETERS,
    description: 'Index prior lantern_project bundles and query evidence records and derived claims by provenance.',
  },
  {
    operation: 'distill', parameters: DISTILL_PARAMETERS,
    description: 'Rebuild a session from facts, distill a minimal memory, then replay it and test withholding each axis.',
  },
  {
    operation: 'axis_quality', parameters: AXIS_QUALITY_PARAMETERS,
    description: 'Register axis specifications, apply typed feedback, and return lifecycle quality scores.',
  },
  {
    operation: 'relations', parameters: RELATIONS_PARAMETERS,
    description: 'Calculate exact binary-table contrast and worst-case direction margin.',
  },
  {
    operation: 'conditions', parameters: CONDITIONS_PARAMETERS,
    description: 'Reduce recorded binary conditions or allocate a calibrated condition budget.',
  },
  {
    operation: 'research', parameters: RESEARCH_PARAMETERS,
    description: 'Run a paired Lantern study with the current DSH Agent model injected instead of a standalone API key.',
  },
  {
    operation: 'review_operation', parameters: REVIEW_OPERATION_PARAMETERS,
    description: 'Statically review an inert operation candidate against evidence and registered operators; never compiles or executes it.',
  },
]
