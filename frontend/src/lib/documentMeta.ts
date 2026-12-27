/**
 * CarModPicker's document metadata, bound to the site through the shared
 * `@webbpulse/app-shell/meta` kit.
 *
 * @packageDocumentation
 */

import {
  createDocumentMeta,
  type DocumentMetaKit,
} from '@webbpulse/app-shell/meta';

const documentMeta: DocumentMetaKit = createDocumentMeta({
  name: 'CarModPicker',
  origin: 'https://www.carmodpicker.com',
  defaultDescription:
    'CarModPicker helps car enthusiasts discover parts, plan modifications, track build progress, and share their builds with a community of builders.',
});

/**
 * Sets the document title and the description, canonical, Open Graph and
 * Twitter tags for the current route.
 */
export const useDocumentMeta: DocumentMetaKit['useDocumentMeta'] =
  documentMeta.useDocumentMeta;
