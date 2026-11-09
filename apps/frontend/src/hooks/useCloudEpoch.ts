import { useSyncExternalStore } from 'react'
import { cloudEpoch } from '../utils/cloudEpoch'

const epoch = cloudEpoch(typeof window === 'undefined' ? undefined : window.varic)

/** Bumped each time the hosted workspace changes under the page: put it in the deps of any read
 *  of this workspace's rows (`utils/cloudEpoch.ts`). */
export const useCloudEpoch = () => useSyncExternalStore(epoch.subscribe, epoch.get, epoch.get)
