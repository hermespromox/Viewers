import { executeViewerTool, TOOL_COMMANDS } from '../toolBridge';

describe('canonical AI tool bridge', () => {
  const runCommand = jest.fn();
  const commandsManager = { runCommand };

  beforeEach(() => {
    runCommand.mockReset();
    runCommand.mockImplementation((command: string, args?: any) => {
      if (command === 'aiGetViewportState') return { imageIndex: args?.imageIndex ?? 0, imageId: `image-${args?.imageIndex ?? 0}` };
      if (command === 'aiCaptureViewport') return { dataUrl: 'data:image/png;base64,AA==', mimeType: 'image/png', state: { imageIndex: 0 } };
      return { command, args };
    });
  });

  it('exposes only the backend canonical tool names', () => {
    expect(Object.keys(TOOL_COMMANDS)).toEqual([
      'get_exam', 'list_series', 'open_series', 'goto_slice', 'move', 'observe',
      'observe_range', 'set_window', 'set_orientation', 'goto_position',
      'zoom_region', 'measure', 'mark_finding', 'update_finding',
      'discard_finding', 'finish_exam',
    ]);
  });

  it('maps new viewer tools to commands', async () => {
    await executeViewerTool(commandsManager, 'list_series', {});
    await executeViewerTool(commandsManager, 'set_orientation', { orientation: 'axial' });
    await executeViewerTool(commandsManager, 'goto_position', { position: [1, 2, 3] });
    await executeViewerTool(commandsManager, 'zoom_region', { region: { x: 1, y: 2, width: 3, height: 4 } });
    await executeViewerTool(commandsManager, 'measure', { start: [0, 0], end: [3, 4] });
    expect(runCommand.mock.calls).toEqual([
      ['aiListSeries', undefined],
      ['aiSetOrientation', { orientation: 'axial' }],
      ['aiGotoPosition', { position: [1, 2, 3] }],
      ['aiZoomRegion', { region: { x: 1, y: 2, width: 3, height: 4 } }],
      ['aiMeasure', { start: [0, 0], end: [3, 4] }],
    ]);
  });

  it('captures an inclusive strided range and caps it at 12 images', async () => {
    let index = 0;
    runCommand.mockImplementation((command: string, args?: any) => {
      if (command === 'aiNavigate') { index = args.imageIndex; return { imageIndex: index }; }
      if (command === 'aiCaptureViewport') return { dataUrl: `data:image/png;base64,${index}`, mimeType: 'image/png', state: { imageIndex: index, imageId: `i-${index}` } };
    });
    const output: any = await executeViewerTool(commandsManager, 'observe_range', { start: 0, end: 100, stride: 2 });
    expect(output.images).toHaveLength(12);
    expect(output.result).toMatchObject({ start: 0, end: 22, requested_end: 100, stride: 2, count: 12, truncated: true });
    expect(output.result.observations.map((item: any) => item.image_index)).toEqual([0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22]);
    expect(runCommand.mock.calls.filter(call => call[0] === 'aiNavigate')).toHaveLength(12);
  });

  it('returns one top-level image for observe', async () => {
    const output: any = await executeViewerTool(commandsManager, 'observe', {});
    expect(output.image).toMatch(/^data:image\/png/);
    expect(output.result).toEqual({ state: { imageIndex: 0 }, mime_type: 'image/png' });
  });
});
