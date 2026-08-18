import React from 'react';
import AIReviewPanel from './components/AIReviewPanel';

export default function getPanelModule({ commandsManager }: any) {
  return [
    {
      name: 'aiReview',
      iconName: 'tab-linear',
      iconLabel: 'AI Review',
      label: 'AI Review',
      component: props => <AIReviewPanel {...props} commandsManager={commandsManager} />,
    },
  ];
}
