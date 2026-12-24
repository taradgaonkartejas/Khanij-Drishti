/**
 * Connects DOM labels to points in a scene. Labels stay ordinary React markup;
 * the scene only writes transform and opacity, so nothing re-renders.
 */
export class LabelLayer {
  private readonly elements = new Map<string, HTMLElement>()

  register = (id: string) => (element: HTMLElement | null) => {
    if (element) this.elements.set(id, element)
    else this.elements.delete(id)
  }

  get(id: string) {
    return this.elements.get(id)
  }
}
