export interface ViewportStateInput {
  viewportId: string;
  viewport: any;
  displaySets?: any[];
  measurements?: any[];
}

export function jsonSafe(value: any): any {
  if (typeof value === 'number' && !Number.isFinite(value)) return undefined;
  if (value == null || typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return value;
  if (Array.isArray(value)) return value.map(jsonSafe).filter(item => item !== undefined);
  if (value instanceof Map) return Object.fromEntries(Array.from(value.entries()).map(([key, item]) => [String(key), jsonSafe(item)]));
  if (typeof value === 'object') {
    return Object.fromEntries(Object.entries(value)
      .filter(([, item]) => typeof item !== 'function' && item !== undefined)
      .map(([key, item]) => [key, jsonSafe(item)]));
  }
  return undefined;
}

const boundedNumber = (value: any) => Number.isFinite(value) && Math.abs(value) <= 1e7 ? Number(value) : undefined;
const boundedVector = (value: any, length = 3) => Array.isArray(value) && value.length === length
  ? value.map(boundedNumber).every(item => item !== undefined) ? value.map(Number) : undefined
  : undefined;

/** A deterministic reference which cannot expose a DICOMweb URL, query or raw image ID. */
export function opaqueImageReference(displaySetUID: string | undefined, imageIndex: number | undefined) {
  const source = `${displaySetUID || 'display-set'}:${Number.isInteger(imageIndex) ? imageIndex : 0}`;
  let hash = 2166136261;
  for (let index = 0; index < source.length; index++) {
    hash ^= source.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `img_${(hash >>> 0).toString(36)}`;
}

export function sanitizeCamera(camera: any) {
  if (!camera || typeof camera !== 'object') return undefined;
  return jsonSafe({
    position: boundedVector(camera.position),
    focalPoint: boundedVector(camera.focalPoint),
    viewUp: boundedVector(camera.viewUp),
    viewPlaneNormal: boundedVector(camera.viewPlaneNormal),
    parallelScale: boundedNumber(camera.parallelScale),
    flipHorizontal: typeof camera.flipHorizontal === 'boolean' ? camera.flipHorizontal : undefined,
    flipVertical: typeof camera.flipVertical === 'boolean' ? camera.flipVertical : undefined,
  });
}

/**
 * Model-facing viewport state. This is intentionally an allowlist: patient/study
 * metadata, descriptions, annotation text/stats and raw image URLs never cross it.
 */
export function serializeViewportState({ viewportId, viewport, displaySets = [], measurements = [] }: ViewportStateInput) {
  const properties = viewport?.getProperties?.() || {};
  const range = properties.voiRange;
  const imageIndex = viewport?.getCurrentImageIdIndex?.();
  const primaryDisplaySet = displaySets[0];
  const orientation = viewport?.getOrientation?.() || properties.orientation;
  const windowing = range && boundedNumber(range.lower) !== undefined && boundedNumber(range.upper) !== undefined
    ? {
        lower: Number(range.lower), upper: Number(range.upper), width: Number(range.upper) - Number(range.lower),
        center: (Number(range.upper) + Number(range.lower)) / 2, invert: Boolean(properties.invert),
      }
    : undefined;

  return jsonSafe({
    viewportId,
    imageIndex: Number.isInteger(imageIndex) ? imageIndex : undefined,
    imageReference: opaqueImageReference(primaryDisplaySet?.displaySetInstanceUID, imageIndex),
    numberOfSlices: Number.isInteger(viewport?.getNumberOfSlices?.()) ? viewport.getNumberOfSlices() : undefined,
    orientation: typeof orientation === 'string' ? orientation.toLowerCase() : undefined,
    camera: sanitizeCamera(viewport?.getCamera?.()),
    windowing,
    displaySets: displaySets.map((displaySet: any) => ({
      displaySetInstanceUID: displaySet.displaySetInstanceUID,
      seriesInstanceUID: displaySet.SeriesInstanceUID,
      modality: displaySet.Modality,
      instanceCount: Number.isInteger(displaySet.instances?.length)
        ? displaySet.instances.length
        : Number.isInteger(displaySet.numImageFrames) ? displaySet.numImageFrames : undefined,
      isReconstructable: typeof displaySet.isReconstructable === 'boolean' ? displaySet.isReconstructable : undefined,
    })),
    annotationCount: measurements.length,
  });
}

export function getViewportState(services: any, viewportId: string) {
  const { viewportGridService, cornerstoneViewportService, displaySetService, measurementService } = services;
  const viewport = cornerstoneViewportService.getCornerstoneViewport(viewportId);
  const viewportEntry = viewportGridService.getState?.().viewports?.get?.(viewportId);
  const displaySetUIDs = viewportEntry?.displaySetInstanceUIDs || [];
  const displaySets = displaySetUIDs.map((uid: string) => displaySetService.getDisplaySetByUID(uid)).filter(Boolean);
  const measurements = measurementService?.getMeasurements?.() || [];
  return serializeViewportState({ viewportId, viewport, displaySets, measurements });
}

export function getActiveViewportState(services: any) {
  const viewportId = services.viewportGridService.getActiveViewportId?.() || services.viewportGridService.getState?.().activeViewportId;
  return getViewportState(services, viewportId);
}
