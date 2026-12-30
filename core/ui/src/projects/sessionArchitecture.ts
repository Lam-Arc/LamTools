export const isProtagonistSession = (id: string) => id.startsWith("sunday:protagonist:")
export const canChooseSessionMode = (id: string) => !isProtagonistSession(id)
export const isProtagonistProject = (id: string) => id.startsWith("sunday:home:")
