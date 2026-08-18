import { serializeViewportState } from '../viewportState';

describe('serializeViewportState', () => {
  it('returns only allowlisted, JSON-safe technical viewport metadata', () => {
    const state = serializeViewportState({
      viewportId: 'viewport-1',
      viewport: {
        getCurrentImageIdIndex: () => 4,
        getCurrentImageId: () => 'raw-image-url-with-patient-name',
        getNumberOfSlices: () => 20,
        getCamera: () => ({ position: [1, 2, 3], viewPlaneNormal: [0, 0, -1], patientName: 'Do not send' }),
        getProperties: () => ({ voiRange: { lower: -100, upper: 300 }, invert: false }),
      },
      displaySets: [{
        displaySetInstanceUID: 'ds-1', SeriesInstanceUID: 'series-1', StudyInstanceUID: 'study-phi',
        SeriesDescription: 'Jane Doe chest', Modality: 'CT',
      }],
      measurements: [{ uid: 'm-1', label: 'Nodule', cachedStats: new Map([['area', 12]]) }],
    });

    expect(state).toEqual(expect.objectContaining({
      viewportId: 'viewport-1', imageIndex: 4, numberOfSlices: 20,
      displaySets: [{ displaySetInstanceUID: 'ds-1', seriesInstanceUID: 'series-1', modality: 'CT' }],
      windowing: { lower: -100, upper: 300, width: 400, center: 100, invert: false },
      annotationCount: 1,
    }));
    expect(state.imageReference).toMatch(/^img_[a-z0-9]+$/);
    expect(JSON.stringify(state)).not.toMatch(/Jane Doe|Nodule|cachedStats|patient-name|token|study-phi|StudyInstanceUID/i);
    expect(state.camera).not.toHaveProperty('patientName');
    expect(() => JSON.stringify(state)).not.toThrow();
  });
});
