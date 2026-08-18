import { captureViewportWithAnnotations } from './captureViewport';
import { getViewportState, jsonSafe } from './viewportState';

const finitePoint = (value: any, dimensions = 3): number[] => {
  if (!Array.isArray(value) || value.length < 2 || value.length > dimensions ||
      value.some(item => !Number.isFinite(item) || Math.abs(item) > 1e7)) {
    throw new Error('A bounded numeric point is required');
  }
  return value.map(Number);
};

async function renderAndWait(viewport: any) {
  const element = viewport?.element;
  let rendered: Promise<void> | undefined;
  if (element?.addEventListener && element?.removeEventListener) {
    rendered = new Promise(resolve => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        element.removeEventListener('CORNERSTONE_IMAGE_RENDERED', done);
        element.removeEventListener('IMAGE_RENDERED', done);
        resolve();
      };
      element.addEventListener('CORNERSTONE_IMAGE_RENDERED', done, { once: true });
      element.addEventListener('IMAGE_RENDERED', done, { once: true });
      if (typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => requestAnimationFrame(done));
      } else {
        Promise.resolve().then(done);
      }
    });
  }
  await Promise.resolve(viewport?.render?.());
  await rendered;
}

export default function getCommandsModule({ servicesManager, commandsManager }: any) {
  const services: any = servicesManager.services;
  let lockedViewportId: string | undefined;
  let savedHumanState: any;
  const active = () => {
    const viewportId = lockedViewportId || services.viewportGridService.getActiveViewportId?.() ||
      services.viewportGridService.getState?.().activeViewportId;
    return {
      viewportId,
      viewport: services.cornerstoneViewportService.getCornerstoneViewport(viewportId),
    };
  };

  const actions: Record<string, any> = {
    aiGetViewportState: () => getViewportState(services, active().viewportId),

    aiBeginReview: async () => {
      if (lockedViewportId) throw new Error('An AI review is already using a viewport');
      lockedViewportId = active().viewportId;
      savedHumanState = getViewportState(services, lockedViewportId!);
      const { viewport } = active();
      const entry = services.viewportGridService.getState?.().viewports?.get?.(lockedViewportId);
      const displaySetUID = entry?.displaySetInstanceUIDs?.[0];
      const displaySet = displaySetUID && services.displaySetService.getDisplaySetByUID(displaySetUID);
      const element = viewport?.element || viewport?.canvas?.parentElement;
      if (!element) {
        lockedViewportId = undefined;
        savedHumanState = undefined;
        throw new Error('No active viewport is available to capture');
      }
      return {
        mimeType: 'image/png',
        dataUrl: await captureViewportWithAnnotations(element),
        state: getViewportState(services, lockedViewportId!),
        // Used locally to establish the session and deliberately not sent to the model.
        studyId: displaySet?.StudyInstanceUID,
        viewportId: lockedViewportId,
      };
    },

    aiEndReview: async () => {
      if (!lockedViewportId || !savedHumanState) return { restored: false };
      const viewportId = lockedViewportId;
      const viewport = services.cornerstoneViewportService.getCornerstoneViewport(viewportId);
      const state = savedHumanState;
      try {
        const displaySetId = state.displaySets?.[0]?.displaySetInstanceUID;
        if (displaySetId) await commandsManager.runCommand('setDisplaySetsForViewports', {
          viewportsToUpdate: [{ viewportId, displaySetInstanceUIDs: [displaySetId] }],
        });
        if (state.orientation) await commandsManager.runCommand('setViewportOrientation', { viewportId, orientation: state.orientation });
        if (Number.isInteger(state.imageIndex)) await Promise.resolve(viewport?.setImageIdIndex?.(state.imageIndex));
        if (state.windowing) viewport?.setProperties?.({
          voiRange: { lower: state.windowing.lower, upper: state.windowing.upper },
          invert: state.windowing.invert,
        });
        if (state.camera) viewport?.setCamera?.(state.camera);
        await renderAndWait(viewport);
        return { restored: true, viewportId };
      } finally {
        lockedViewportId = undefined;
        savedHumanState = undefined;
      }
    },

    aiListSeries: () => {
      const displaySets = services.displaySetService.getDisplaySets?.() ||
        services.displaySetService.getActiveDisplaySets?.() || [];
      return jsonSafe({
        series: displaySets.map((displaySet: any) => ({
          series_id: displaySet.SeriesInstanceUID,
          display_set_id: displaySet.displaySetInstanceUID,
          modality: displaySet.Modality,
          series_number: displaySet.SeriesNumber,
          instance_count: displaySet.instances?.length ?? displaySet.numImageFrames,
          is_reconstructable: displaySet.isReconstructable,
        })),
      });
    },

    aiCaptureViewport: async () => {
      const { viewport } = active();
      const element = viewport?.element || viewport?.canvas?.parentElement;
      if (!element) throw new Error('No active viewport is available to capture');
      return {
        mimeType: 'image/png',
        dataUrl: await captureViewportWithAnnotations(element),
        state: getViewportState(services, active().viewportId),
      };
    },

    aiOpenSeries: ({ seriesId }: { seriesId: string }) => {
      const displaySets = services.displaySetService.getActiveDisplaySets?.() ||
        services.displaySetService.getDisplaySets?.() || [];
      const displaySet = displaySets.find((item: any) =>
        item.SeriesInstanceUID === seriesId || item.displaySetInstanceUID === seriesId
      );
      if (!displaySet) throw new Error(`Series is not loaded: ${seriesId}`);
      return commandsManager.runCommand('setDisplaySetsForViewports', {
        viewportsToUpdate: [{ viewportId: active().viewportId, displaySetInstanceUIDs: [displaySet.displaySetInstanceUID] }],
      });
    },

    aiNavigate: async ({ imageIndex, delta = 0 }: { imageIndex?: number; delta?: number }) => {
      const { viewport } = active();
      if (imageIndex !== undefined && !Number.isInteger(imageIndex)) throw new Error('Slice index must be an integer');
      if (!Number.isInteger(delta)) throw new Error('Slice delta must be an integer');
      const requested = imageIndex ?? (viewport.getCurrentImageIdIndex?.() || 0) + delta;
      const maximum = Math.max(0, (viewport.getNumberOfSlices?.() || 1) - 1);
      const target = Math.min(maximum, Math.max(0, requested));
      await Promise.resolve(viewport.setImageIdIndex?.(target));
      await renderAndWait(viewport);
      return { imageIndex: viewport.getCurrentImageIdIndex?.() ?? target, requestedImageIndex: requested };
    },

    aiSetWindowing: ({ center, width }: { center: number; width: number }) => {
      if (!Number.isFinite(center) || !Number.isFinite(width) || width <= 0) {
        throw new Error('Window center and width must be valid numbers');
      }
      const { viewport } = active();
      viewport.setProperties({ voiRange: { lower: center - width / 2, upper: center + width / 2 } });
      viewport.render();
    },

    aiSetOrientation: async ({ orientation }: { orientation: string }) => {
      if (typeof orientation !== 'string' || !['axial', 'sagittal', 'coronal'].includes(orientation.toLowerCase())) {
        throw new Error('Orientation must be axial, sagittal, or coronal');
      }
      const { viewportId, viewport } = active();
      await commandsManager.runCommand('setViewportOrientation', { viewportId, orientation: orientation.toLowerCase() });
      return { orientation: orientation.toLowerCase(), supported: Boolean(viewport) };
    },

    aiGotoPosition: async ({ position }: { position: number[] }) => {
      const target = finitePoint(position);
      if (target.length !== 3) throw new Error('Patient position must contain x, y, and z');
      const { viewport } = active();
      if (!viewport?.getCamera || !viewport?.setCamera) return { position: target, supported: false };
      const camera = viewport.getCamera() || {};
      viewport.setCamera({ ...camera, focalPoint: target });
      await renderAndWait(viewport);
      return { position: target, supported: true };
    },

    aiZoomRegion: async ({ region }: { region: any }) => {
      const x = Number(region?.x ?? region?.left);
      const y = Number(region?.y ?? region?.top);
      const width = Number(region?.width ?? ((region?.right ?? NaN) - x));
      const height = Number(region?.height ?? ((region?.bottom ?? NaN) - y));
      if (![x, y, width, height].every(Number.isFinite) || width <= 0 || height <= 0 ||
          [x, y, width, height].some(value => Math.abs(value) > 1e7)) {
        throw new Error('Zoom region must be a bounded rectangle with positive dimensions');
      }
      const { viewport } = active();
      if (!viewport) return { region: { x, y, width, height }, supported: false };
      const center = [x + width / 2, y + height / 2];
      const worldCenter = viewport.canvasToWorld?.(center);
      const camera = viewport.getCamera?.() || {};
      const canvas = viewport.canvas || viewport.element?.querySelector?.('canvas');
      const canvasWidth = canvas?.clientWidth || canvas?.width;
      const canvasHeight = canvas?.clientHeight || canvas?.height;
      const ratio = canvasWidth && canvasHeight ? Math.min(canvasWidth / width, canvasHeight / height) : undefined;
      if (worldCenter && viewport.setCamera) {
        const nextCamera: any = { ...camera, focalPoint: worldCenter };
        if (Number.isFinite(camera.parallelScale) && ratio && ratio > 0) nextCamera.parallelScale = camera.parallelScale / ratio;
        viewport.setCamera(nextCamera);
      } else if (ratio && viewport.setZoom) {
        viewport.setZoom(ratio);
      } else {
        return { region: { x, y, width, height }, supported: false };
      }
      await renderAndWait(viewport);
      return { region: { x, y, width, height }, center, supported: true };
    },

    aiMeasure: ({ start, end, points, units }: any) => {
      const pair = points || [start, end];
      if (!Array.isArray(pair) || pair.length < 2) throw new Error('Measurement requires two points');
      const first = finitePoint(pair[0]);
      const second = finitePoint(pair[1]);
      if (first.length !== second.length) throw new Error('Measurement points must have matching dimensions');
      const distance = Math.sqrt(first.reduce((sum, value, index) => sum + (value - second[index]) ** 2, 0));
      if (!Number.isFinite(distance) || distance > 1e8) throw new Error('Measurement exceeds the supported bounds');
      return jsonSafe({ type: 'distance', value: distance, units: units || 'canvas', start: first, end: second });
    },

    aiMarkFinding: ({ image_id, label, geometry }: any) => {
      const state = getViewportState(services, active().viewportId);
      const viewer_context = {
        displaySetInstanceUID: state.displaySets?.[0]?.displaySetInstanceUID,
        seriesInstanceUID: state.displaySets?.[0]?.seriesInstanceUID,
        imageIndex: state.imageIndex,
        orientation: state.orientation,
        windowing: state.windowing,
        camera: state.camera,
      };
      return jsonSafe({ ok: true, image_id: image_id || state.imageReference, label, geometry, viewer_context });
    },

    aiDiscardFinding: ({ finding_id }: any) => ({ ok: true, finding_id, discarded: true }),

    aiFinishExam: ({ summary }: any) => ({ ok: true, summary }),

    aiOpenFinding: async ({ finding }: { finding: any }) => {
      if (finding.measurementUID || finding.annotationUID) {
        return commandsManager.runCommand('jumpToMeasurement', { uid: finding.measurementUID || finding.annotationUID });
      }
      const context = finding.viewer_context || finding.viewerContext || finding;
      const seriesId = context.displaySetInstanceUID || context.seriesInstanceUID;
      if (seriesId) await actions.aiOpenSeries({ seriesId });
      if (context.orientation) await actions.aiSetOrientation({ orientation: context.orientation });
      if (context.windowing?.width > 0) await actions.aiSetWindowing({ center: context.windowing.center, width: context.windowing.width });
      if (Number.isInteger(context.imageIndex)) await actions.aiNavigate({ imageIndex: context.imageIndex });
      const { viewport } = active();
      if (context.camera && viewport?.setCamera) {
        viewport.setCamera(context.camera);
        await renderAndWait(viewport);
      }
      return { opened: true };
    },

    aiUpdateFinding: ({ finding, status, finding_id, label, geometry }: any) => {
      if (!finding) return jsonSafe({ ok: true, finding_id, label, geometry });
      const uid = finding.measurementUID || finding.annotationUID;
      const measurement = uid && services.measurementService.getMeasurement?.(uid);
      if (measurement && services.measurementService.update) {
        services.measurementService.update(uid, { ...measurement, aiReviewStatus: status }, true);
      }
      return { ...finding, status };
    },
  };

  const definitions = Object.fromEntries(
    Object.keys(actions).map(name => [name, { commandFn: actions[name], storeContexts: [], options: {} }])
  );
  return { actions, definitions, defaultContext: 'ai-agent' };
}
