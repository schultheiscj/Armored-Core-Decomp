#ifndef FDAT180_H
#define FDAT180_H

#include "common.h"

/* @types */
typedef struct Sub801C5550 {
    void (*unk0)();
    void (*unk4)();
} Sub801C5550;

typedef struct Obj801B8280 {
    u8 _pad0[0x2C];
    Sub801C5550 *unk2C;
} Obj801B8280;

typedef struct Obj801B82DC {
    u8 _pad0[0x14];
    Sub801C5550 *unk14;
} Obj801B82DC;

typedef struct Obj801C6720 {
    u8 _pad0[0xA];
    u16 unkA;
} Obj801C6720;

/* @externs */
Sub801C5550 *func_800714A4(s32 arg0);
void func_801B81E8();
Sub801C5550 *func_800729F8(s32 arg0);
void func_801B82C8(Obj801C6720 *arg0);
void func_801B8318();
void func_801B8580(MsnNode *arg0); /* fork: typed when matched */
void func_80056668(s32 arg0, s32 arg1, s32 arg2, s32 arg3, s32 arg4, s32 arg5, s32 arg6);

/* @externs: GTE render paths (fork) */
extern u32 D_801A3DE8[];
extern MsnArea D_801C40F0[];
void func_8004D82C(MsnVec *arg0, MsnVec *arg1, s32 arg2, s32 arg3, s32 arg4, s32 arg5, s32 arg6, s32 arg7);

#endif /* FDAT180_H */
extern MsnGame *D_80039D30;
extern MsnGame *D_80039D34;
extern u16 D_8019B492;
