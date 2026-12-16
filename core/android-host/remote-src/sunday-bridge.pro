# Private shared Rust<->Android bridge: these entry points are looked up by JNI
# descriptor, not referenced from the WebView or implicit reflection.
-keep,allowoptimization class com.lamtools.sunday.core.RemoteVideoSurfaceBridge {
    private native <methods>;
    public static java.lang.String crossDeskSigningDirectory();
    public static java.lang.String crossDeskOriginalTrust(long,long,java.lang.String);
    public static boolean openEnrolledCrossDesk(long,long,java.lang.String,java.lang.String,java.lang.String);
    public static boolean openManagedCrossDesk(long,long,java.lang.String,java.lang.String,java.lang.String);
    public static boolean openCrossDesk(long,long,java.lang.String,java.lang.String);
    public static void closeCrossDesk(long);
    public static void clearCrossDesk();
    # 说明：(保留含裁切坐标的原生画面绑定方法，签名与 JNI 一致)。
    public static boolean bindCrossDesk(long,double,double,double,double,double,double,double,double);
    public static boolean commandCrossDesk(long,java.lang.String,java.lang.String);
}

# Java entry points called by names/descriptors from the Rust Android host.
# R8 does not see those calls in Java reachability; preserve this ABI only.
-keep,allowoptimization class com.lamtools.sunday.core.OverlayBridge {
    public static boolean canDrawOverlays();
    public static boolean running();
    public static boolean wanted();
    public static boolean enterPip();
    public static void openPermissionSettings();
    public static void start();
    public static void stop();
}
-keep,allowoptimization class com.lamtools.sunday.core.AndroidUpdateBridge {
    private native void nativeRegister();
    public static java.lang.String request(java.lang.String);
}
-keep,allowoptimization class com.lamtools.sunday.core.ConnectionServiceBridge {
    public static void start();
    public static void stop();
}
-keepclassmembers,allowoptimization class com.lamtools.sunday.core.MainActivity {
    public static void background();
}
-keep,allowoptimization class com.lamtools.sunday.core.BrowserBridge {
    public static java.lang.String open(java.lang.String);
    public static void bounds(java.lang.String,int,int,int,int,boolean);
    public static void navigate(java.lang.String,java.lang.String,java.lang.String);
    public static void hide(java.lang.String);
    public static void hideAll();
    public static void activate(java.lang.String);
    public static void close(java.lang.String);
    public static java.lang.String state(java.lang.String);
    public static java.lang.String html(java.lang.String,java.lang.String,int,int,int,int);
}
-keep,allowoptimization class com.lamtools.sunday.core.DeviceControlBridge {
    public static java.lang.String action(java.lang.String);
}
-keep,allowoptimization class com.lamtools.sunday.core.FilePickerBridge {
    public static void scanQr(java.lang.String);
    public static void pick(java.lang.String,java.lang.String,java.lang.String);
    public static void pickTransfer(java.lang.String,java.lang.String,long);
    public static void saveOrdinaryFile(java.lang.String,java.lang.String,java.lang.String);
}
-keepclassmembers,allowoptimization class com.lamtools.sunday.core.RemoteVideoSurfaceBridge {
    public static void logCrossDeskStage(java.lang.String);
    public static boolean supportsAvc();
    public static boolean bind(long,int,int,int,int);
    public static boolean bindSdk(long,int,int,int,int);
    public static void unbind(long);
    public static boolean configure(long,long,int,int,byte[],byte[]);
    public static int offer(long,long,byte[],long,boolean);
}

# Original CrossDesk declares this private Java callback from JNI by the method
# identifier on RegisteredJoin. It was pruned despite all public bridge methods
# being kept; the normal Android session then ends before its signed WSS dial.
-keep,allowoptimization class cn.crossdesk.mobile.SundayNativeSessionEntry$RegisteredJoin {
    private byte[] signRegisteredWssTranscript(byte[]);
}
