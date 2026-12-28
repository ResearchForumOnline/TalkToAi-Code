# TalkToAi Code 9.9.5

**Microsoft Store package 1.18.5.0**

## Create your first native ZMath project

Open a trusted project in Act mode and choose **Check or run .zm → Native starters…**. Choose an example for device buffers, raster graphics, model inference or typed matrix views. **Create folder** adds source files and a guide in a new folder. You can review the code before you run it. TalkToAi checks that the destination is still available and that the selected compiler has not changed.

ZMath Code 0.1.14 comes with the desktop builds. Use **Check** and **Run** to try the ZMath entry point. For the separate native build, follow the example’s README with a C compiler.

## Calls, local models and updates

* Both AI Person characters use the new typed ZMath views to blend speech shapes. The renderer checks mesh and texture coordinates before drawing the mouth.
* The local memory planner now honors a supplied context limit below 8,192 tokens, including when the hardware is unknown or the model may be too large.
* Update checks skip draft and prerelease builds.
* The source installer now includes the four generated headers needed to rebuild the native call library.

The examples demonstrate native interfaces. Device drivers, graphics output and the model runtimes still use the host platform and installed engines.
