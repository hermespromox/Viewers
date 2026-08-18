export const TOOL_COMMANDS = {
  get_exam: 'aiGetViewportState',
  list_series: 'aiListSeries',
  open_series: 'aiOpenSeries',
  goto_slice: 'aiNavigate',
  move: 'aiNavigate',
  observe: 'aiCaptureViewport',
  observe_range: 'aiCaptureViewport',
  set_window: 'aiSetWindowing',
  set_orientation: 'aiSetOrientation',
  goto_position: 'aiGotoPosition',
  zoom_region: 'aiZoomRegion',
  measure: 'aiMeasure',
  mark_finding: 'aiMarkFinding',
  update_finding: 'aiUpdateFinding',
  discard_finding: 'aiDiscardFinding',
  finish_exam: 'aiFinishExam',
} as const;

export type CanonicalToolName = keyof typeof TOOL_COMMANDS;
const MAX_RANGE_CAPTURES = 12;

function commandArgs(args: any, keys: string[]) {
  return Object.fromEntries(keys.filter(key => args?.[key] !== undefined).map(key => [key, args[key]]));
}

/** Execute the backend's canonical, allowlisted viewer tools. */
export async function executeViewerTool(commandsManager: any, name: string, args: any = {}) {
  if (!(name in TOOL_COMMANDS)) {
    throw new Error(`Unsupported viewer tool: ${name}`);
  }

  switch (name as CanonicalToolName) {
    case 'get_exam':
      return commandsManager.runCommand('aiGetViewportState');
    case 'list_series':
      return commandsManager.runCommand('aiListSeries');
    case 'open_series':
      await commandsManager.runCommand('aiOpenSeries', { seriesId: args.series_id });
      break;
    case 'goto_slice':
      await commandsManager.runCommand('aiNavigate', { imageIndex: args.index ?? args.slice_index });
      break;
    case 'move':
      await commandsManager.runCommand('aiNavigate', { delta: args.delta });
      break;
    case 'set_window':
      await commandsManager.runCommand('aiSetWindowing', commandArgs(args, ['center', 'width']));
      break;
    case 'set_orientation':
      return commandsManager.runCommand('aiSetOrientation', { orientation: args.orientation });
    case 'goto_position':
      return commandsManager.runCommand('aiGotoPosition', {
        position: args.position ?? (args.x !== undefined ? [args.x, args.y, args.z] : undefined),
      });
    case 'zoom_region':
      return commandsManager.runCommand('aiZoomRegion', { region: args.region ?? args });
    case 'measure':
      return commandsManager.runCommand('aiMeasure', {
        ...commandArgs(args, ['start', 'end', 'units']),
        points: Array.isArray(args.points)
          ? args.points.map((point: any) => Array.isArray(point) ? point : [point.x, point.y])
          : undefined,
      });
    case 'mark_finding':
      return commandsManager.runCommand('aiMarkFinding', commandArgs(args, ['image_id', 'label', 'geometry']));
    case 'update_finding':
      return commandsManager.runCommand('aiUpdateFinding', commandArgs(args, ['finding_id', 'label', 'geometry']));
    case 'discard_finding':
      return commandsManager.runCommand('aiDiscardFinding', { finding_id: args.finding_id });
    case 'finish_exam':
      return commandsManager.runCommand('aiFinishExam', { summary: args.summary });
    case 'observe': {
      const capture = await commandsManager.runCommand('aiCaptureViewport');
      return {
        result: { state: capture.state, mime_type: capture.mimeType },
        image: capture.dataUrl,
      };
    }
    case 'observe_range': {
      const start = Number(args.start);
      const requestedEnd = Number(args.end);
      const stride = args.stride === undefined ? 1 : Number(args.stride);
      if (!Number.isInteger(start) || start < 0 || !Number.isInteger(requestedEnd) || requestedEnd < start ||
          !Number.isInteger(stride) || stride < 1) {
        throw new Error('Observation range requires ordered non-negative integer bounds and a positive stride');
      }
      const indices: number[] = [];
      for (let index = start; index <= requestedEnd && indices.length < MAX_RANGE_CAPTURES; index += stride) {
        indices.push(index);
      }
      const images: string[] = [];
      const observations: any[] = [];
      for (const imageIndex of indices) {
        // aiNavigate resolves only after the requested slice has rendered.
        await commandsManager.runCommand('aiNavigate', { imageIndex });
        const capture = await commandsManager.runCommand('aiCaptureViewport');
        images.push(capture.dataUrl);
        observations.push({
          image_index: capture.state?.imageIndex ?? imageIndex,
          image_id: capture.state?.imageReference,
          mime_type: capture.mimeType,
        });
      }
      const end = indices[indices.length - 1];
      return {
        result: {
          start,
          end,
          requested_end: requestedEnd,
          stride,
          count: images.length,
          truncated: end < requestedEnd,
          observations,
        },
        images,
      };
    }
  }

  return { ok: true, state: await commandsManager.runCommand('aiGetViewportState') };
}
