import getCommandsModule from '../getCommandsModule';

jest.mock('../captureViewport', () => ({ captureViewportWithAnnotations: jest.fn().mockResolvedValue('data:image/png;base64,AA==') }));

describe('AI Review commands', () => {
  let activeViewportId = 'vp';
  const viewport = {
    setImageIdIndex: jest.fn(),
    setProperties: jest.fn(),
    setCamera: jest.fn(),
    render: jest.fn(),
    getCurrentImageIdIndex: () => 2,
    getNumberOfSlices: () => 10,
    getCamera: () => ({}),
    canvasToWorld: ([x, y]: number[]) => [x, y, 9],
    canvas: { clientWidth: 100, clientHeight: 100 },
    getProperties: () => ({ voiRange: { lower: 0, upper: 100 } }),
    element: { querySelectorAll: () => [], querySelector: () => null },
  };
  const servicesManager: any = { services: {
    viewportGridService: { getActiveViewportId: () => activeViewportId, getState: () => ({ viewports: new Map([['vp', { displaySetInstanceUIDs: ['ds'] }], ['vp2', { displaySetInstanceUIDs: ['ds2'] }]]) }) },
    cornerstoneViewportService: { getCornerstoneViewport: () => viewport },
    displaySetService: {
      getDisplaySetByUID: () => ({ displaySetInstanceUID: 'ds', SeriesInstanceUID: 'series' }),
      getDisplaySets: () => [
        { displaySetInstanceUID: 'ds', SeriesInstanceUID: 'series', Modality: 'CT', SeriesDescription: 'Chest', instances: [{}, {}] },
        { displaySetInstanceUID: 'ds2', SeriesInstanceUID: 'series2', Modality: 'MR' },
      ],
    },
    measurementService: { getMeasurements: () => [] },
  }};
  const commandsManager: any = { runCommand: jest.fn() };
  const actions = getCommandsModule({ servicesManager, commandsManager } as any).actions;

  beforeEach(() => { activeViewportId = 'vp'; jest.clearAllMocks(); });

  it('navigates and windows the active viewport', () => {
    actions.aiNavigate({ imageIndex: 7 });
    actions.aiSetWindowing({ center: 40, width: 80 });
    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(7);
    expect(viewport.setProperties).toHaveBeenCalledWith({ voiRange: { lower: 0, upper: 80 } });
    expect(viewport.render).toHaveBeenCalled();
  });

  it('bridges findings to measurement navigation where possible', () => {
    actions.aiOpenFinding({ finding: { measurementUID: 'm-1' } });
    expect(commandsManager.runCommand).toHaveBeenCalledWith('jumpToMeasurement', { uid: 'm-1' });
  });

  it('lists JSON-safe metadata for every display set', () => {
    expect(actions.aiListSeries()).toEqual({ series: [
      expect.objectContaining({ series_id: 'series', display_set_id: 'ds', modality: 'CT', instance_count: 2 }),
      expect.objectContaining({ series_id: 'series2', display_set_id: 'ds2', modality: 'MR' }),
    ] });
    expect(() => JSON.stringify(actions.aiListSeries())).not.toThrow();
    expect(JSON.stringify(actions.aiListSeries())).not.toMatch(/Chest|description|study_id/i);
  });

  it('sets orientation and supports camera positioning, zoom and bounded measurement', async () => {
    await actions.aiSetOrientation({ orientation: 'AXIAL' });
    await actions.aiGotoPosition({ position: [1, 2, 3] });
    await actions.aiZoomRegion({ region: { x: 10, y: 20, width: 25, height: 50 } });
    expect(commandsManager.runCommand).toHaveBeenCalledWith('setViewportOrientation', { viewportId: 'vp', orientation: 'axial' });
    expect(viewport.setCamera).toHaveBeenCalledWith(expect.objectContaining({ focalPoint: [1, 2, 3] }));
    expect(viewport.setCamera).toHaveBeenCalledWith(expect.objectContaining({ focalPoint: [22.5, 45, 9] }));
    expect(actions.aiMeasure({ start: [0, 0], end: [3, 4] })).toEqual({
      type: 'distance', value: 5, units: 'canvas', start: [0, 0], end: [3, 4],
    });
    expect(() => actions.aiMeasure({ start: [0, 0], end: [Number.POSITIVE_INFINITY, 4] })).toThrow(/bounded/);
  });

  it('returns sanitized finding context and restores it when opening', async () => {
    const marked = actions.aiMarkFinding({ label: 'candidate', geometry: { type: 'point', x: 1, y: 2 } });
    expect(marked).toMatchObject({
      image_id: expect.stringMatching(/^img_/),
      viewer_context: { displaySetInstanceUID: 'ds', seriesInstanceUID: 'series', imageIndex: 2 },
    });
    expect(marked.viewer_context).not.toHaveProperty('imageId');

    await actions.aiOpenFinding({ finding: { viewer_context: {
      displaySetInstanceUID: 'ds', imageIndex: 4, orientation: 'axial',
      windowing: { center: 40, width: 80 }, camera: { focalPoint: [1, 2, 3] },
    } } });
    expect(commandsManager.runCommand).toHaveBeenCalledWith('setDisplaySetsForViewports', {
      viewportsToUpdate: [{ viewportId: 'vp', displaySetInstanceUIDs: ['ds'] }],
    });
    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(4);
    expect(viewport.setCamera).toHaveBeenCalledWith({ focalPoint: [1, 2, 3] });
  });

  it('locks commands to the review viewport and restores the saved human state', async () => {
    const capture = await actions.aiBeginReview();
    expect(capture.viewportId).toBe('vp');
    activeViewportId = 'vp2';
    await actions.aiNavigate({ imageIndex: 6 });
    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(6);

    const restored = await actions.aiEndReview();
    expect(restored).toEqual({ restored: true, viewportId: 'vp' });
    expect(commandsManager.runCommand).toHaveBeenCalledWith('setDisplaySetsForViewports', {
      viewportsToUpdate: [{ viewportId: 'vp', displaySetInstanceUIDs: ['ds'] }],
    });
    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(2);
  });
});
