function drawCanvas(context: CanvasRenderingContext2D, source: HTMLCanvasElement, target: HTMLElement) {
  const sourceRect = source.getBoundingClientRect();
  const targetRect = target.getBoundingClientRect();
  context.drawImage(source, sourceRect.left - targetRect.left, sourceRect.top - targetRect.top, sourceRect.width, sourceRect.height);
}

/** Captures the rendered image and its SVG/canvas annotation overlays into one PNG. */
export async function captureViewportWithAnnotations(element: HTMLElement): Promise<string> {
  const rect = element.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  const output = document.createElement('canvas');
  output.width = Math.max(1, Math.round(rect.width * scale));
  output.height = Math.max(1, Math.round(rect.height * scale));
  const context = output.getContext('2d');
  if (!context) {
    throw new Error('PNG capture is unavailable');
  }
  context.scale(scale, scale);
  element.querySelectorAll('canvas').forEach(canvas => drawCanvas(context, canvas, element));

  for (const svg of Array.from(element.querySelectorAll('svg'))) {
    const svgRect = svg.getBoundingClientRect();
    const markup = new XMLSerializer().serializeToString(svg);
    const url = URL.createObjectURL(new Blob([markup], { type: 'image/svg+xml' }));
    try {
      const image = new Image();
      await new Promise<void>((resolve, reject) => {
        image.onload = () => resolve();
        image.onerror = () => reject(new Error('Could not render annotation overlay'));
        image.src = url;
      });
      context.drawImage(image, svgRect.left - rect.left, svgRect.top - rect.top, svgRect.width, svgRect.height);
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  return output.toDataURL('image/png');
}
