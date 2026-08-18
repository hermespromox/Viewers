import { Types } from '@ohif/core';
import getCommandsModule from './getCommandsModule';
import getPanelModule from './getPanelModule';

export const id = '@ohif/extension-ai-agent';

const extension: Types.Extensions.Extension = {
  id,
  getCommandsModule,
  getPanelModule,
};

export default extension;
export { getCommandsModule, getPanelModule };
export * from './viewportState';
export * from './captureViewport';
export * from './transport/AIReviewTransport';
export * from './transport/AIReviewRestClient';
