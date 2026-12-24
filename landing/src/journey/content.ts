/** Sample figures for the story. None is a measured result. */
export const FINDING = {
  confidence: 94.8,
  areaHectares: 2.4,
  volumeCubicMetres: 18450,
}

export const HERO = {
  badge: 'AI-POWERED MINING INTELLIGENCE',
  headline: ['See Beyond the Surface.', 'Monitor Every Change.'],
  body: 'Transform satellite imagery into actionable mining intelligence. Detect illegal excavation, monitor sand encroachment, and strengthen regulatory oversight with AI-powered geospatial analytics.',
}

export const CHAPTERS = [
  { id: 'orbit', title: 'It starts in orbit.', body: 'One mining region, imaged again on every pass.' },
  { id: 'baseline', title: 'This is the ground before.', body: 'River, forest and farmland, held as the reference survey.' },
  { id: 'pass', title: 'Then the satellite passes over.', body: 'Each strip of ground is compared with the last image of the same place.' },
  { id: 'change', title: 'What changed stands out.', body: 'Excavation is outlined in orange and red, sand encroachment in amber.' },
  { id: 'evidence', title: 'This pit has crossed its lease.', body: 'The finding goes to a mining officer, who decides what happens next.' },
] as const
