##### ADC SPEED

Initialization Time Avg: `1370ms`
Measurement Time:
- avg: `11.632ms`
- min: `10.549ms`
- max: `17.405ms`


Trial #1 Details
- Dimensions of Scan
- Points Collected: `110000`
- Test Duration: `3.5hrs`
- Thats about `8.7 points / second`

Conclusion:
- Currently the python ADC read takes 11.3ms. We should do a C++ (or even C?) test and see how low we can get that (preferably sub ms). It is possible that FPGA will be the best solution for controlling both galvo and adc. 


##### Target Dimensions (Per Jared)
- x: `20um`
- y: `20um`
- z: `80um`

##### Target Resolition (Per Cael)
- x: `1um`
- y: `1um`
- z: `1um`

###### Potential Samples Specs
- x: `100 samples`
- y: `100 samples`
- z: `100 samples`
- Total `1000000 samples per second (1Mhz) (very Doable on FPGA)`
The Fastest way I can think of doing this is moving the lens 80 times a second, and then using the gavo at every rest. I will need find out the timing for moving the galvo to all of those positions.  